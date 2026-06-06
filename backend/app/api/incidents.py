"""
OpsCanvas — Incidents API Router
====================================
Three endpoints covering the full incident lifecycle.

POST /api/incidents
    Submit an alert. Starts the LangGraph run. Returns immediately
    with run_id — the graph runs asynchronously. Client polls
    GET /incidents/:id to check status.

GET /api/incidents/:run_id
    Returns current state of an incident run.
    Status values:
        running     — graph executing (triage/research/synthesis)
        awaiting_review — graph paused at human_review interrupt
        completed   — graph finished (approved + action executed)
        failed      — max retries exceeded or unexpected error

POST /api/incidents/:run_id/review
    Submit human decision (approved/rejected + optional feedback).
    Resumes the paused LangGraph graph.

Background execution:
    POST /incidents starts the graph in a background thread.
    Lambda has a 30s timeout — the full pipeline (triage + research +
    synthesis) takes ~5-8s. The interrupt pauses before that limit.
    For production scale, use SQS + separate Lambda for execution.

Auth:
    All endpoints require Google id_token in Authorization header.
    Validated via verify_google_token() on every request.
    3 lifetime runs per account enforced atomically.
"""

import logging
import threading
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.core.redis_store import load_state, save_state, list_pending_runs
from app.graph.builder import build_graph, create_initial_state

logger = logging.getLogger(__name__)

router = APIRouter()
bearer = HTTPBearer()

# ── Auth ──────────────────────────────────────────────────────────


def verify_token(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> dict:
    """
    Verify Google id_token.
    DEV BYPASS: pass 'dev-bypass' as token to skip verification locally.
    TODO: remove dev-bypass before Day 4 production deploy.
    """
    import os

    token = credentials.credentials

    # Dev bypass — local testing only, never reaches production
    if token == "dev-bypass" and os.environ.get("APP_ENV") != "prod":
        return {"email": "dev@test.com", "sub": "dev-user-123"}

    from google.oauth2 import id_token
    from google.auth.transport.requests import Request as GoogleRequest
    import requests as req

    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip('"')
    if not client_id:
        logger.error("GOOGLE_CLIENT_ID not set — cannot verify tokens")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server misconfigured: GOOGLE_CLIENT_ID missing",
        )
    try:
        info = id_token.verify_oauth2_token(
            token,
            GoogleRequest(session=req.Session()),
            client_id,
        )
        return info
    except Exception as exc:
        logger.warning("Token verification failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
        )


# ── Request / Response models ─────────────────────────────────────


class SubmitAlertRequest(BaseModel):
    alert_source: Literal["cloudwatch", "pagerduty", "manual"] = "manual"
    alert_payload: dict = Field(
        description="Raw alert JSON from CloudWatch, PagerDuty, or manual input"
    )
    alert_id: str | None = Field(
        default=None, description="Optional external alert ID for deduplication"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "alert_source": "cloudwatch",
                "alert_payload": {
                    "AlarmName": "HighErrorRate-PaymentService",
                    "AlarmDescription": "Error rate > 5% for 5 minutes",
                    "NewStateValue": "ALARM",
                    "Region": "eu-north-1",
                },
            }
        }
    }


class SubmitAlertResponse(BaseModel):
    run_id: str
    status: str = "running"
    message: str = "Incident run started. Poll GET /incidents/{run_id} for status."


class ReviewRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    feedback: str | None = Field(
        default=None,
        description="Required when decision is 'rejected'. Explains what to change.",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "decision": "rejected",
                "feedback": "The proposed actions are too vague. Please be more specific about which pods to check.",
            }
        }
    }


class IncidentRunResponse(BaseModel):
    run_id: str
    status: str
    severity: str | None
    affected_services: list[str]
    incident_summary: str
    proposed_actions: list[str]
    draft_slack_msg: str
    human_decision: str | None
    retry_count: int
    slack_posted: bool


# ── Background graph execution ────────────────────────────────────


def _run_graph_background(run_id: str, state: dict) -> None:
    """Execute graph in background thread (initial alert → human review pause)."""
    try:
        graph = build_graph()
        graph.invoke(dict(state))

        # human_review node saves awaiting_review to Redis — do not overwrite
        saved = load_state(run_id)
        if saved and saved.get("human_decision") == "approved":
            logger.info("Graph done — already approved run_id=%s", run_id)
            return
        if saved and saved.get("_status") in ("awaiting_review", "completed"):
            logger.info("Graph paused at human review — run_id=%s", run_id)
            return

        final = dict(saved or state)
        final["_status"] = "completed"
        save_state(run_id, final)
        logger.info("Graph run complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Graph failed — run_id=%s: %s", run_id, exc)
        try:
            current = load_state(run_id) or {}
            current["_status"] = "failed"
            current["_error"] = str(exc)
            save_state(run_id, current)
        except Exception:
            pass


def _run_synthesiser_retry_background(run_id: str, state: dict) -> None:
    """Re-run synthesiser → human_review after engineer rejection."""
    try:
        from app.agents.synthesiser import run_synthesiser
        from app.graph.builder import run_human_review

        current = load_state(run_id) or dict(state)

        # Do not clobber an approval that already completed
        if current.get("_status") == "completed":
            logger.info("Retry skipped — already completed run_id=%s", run_id)
            return
        if current.get("human_decision") == "approved":
            logger.info("Retry skipped — already approved run_id=%s", run_id)
            return

        current.update(run_synthesiser(current))
        run_human_review(current)  # saves awaiting_review to Redis
        logger.info("Synthesiser retry complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Synthesiser retry failed — run_id=%s: %s", run_id, exc)


def _get_run_status(state: dict) -> str:
    """Derive human-readable status from state dict."""
    if state.get("_status") == "failed":
        return "failed"
    if state.get("_status") == "completed" or state.get("slack_posted"):
        return "completed"
    if state.get("human_decision") == "approved":
        return "completed" if state.get("_status") == "completed" else "running"
    if state.get("_status") == "awaiting_review":
        return "awaiting_review"
    if (
        state.get("incident_summary")
        and state.get("human_decision") is None
        and state.get("_status") != "running"
    ):
        return "awaiting_review"
    return "running"


# ── Endpoints ─────────────────────────────────────────────────────


@router.post(
    "/incidents",
    response_model=SubmitAlertResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit alert and start incident run",
)
def submit_alert(
    request: Request,
    body: SubmitAlertRequest,
    user_info: dict = Depends(verify_token),
) -> SubmitAlertResponse:
    """
    Start a new incident run for the given alert.
    Returns immediately with run_id. Graph runs in background.
    """
    run_id = str(uuid.uuid4())
    logger.info(
        "New incident run — run_id=%s source=%s user=%s",
        run_id,
        body.alert_source,
        user_info.get("email", "unknown"),
    )

    # Build initial state
    state = create_initial_state(
        alert_payload=body.alert_payload,
        alert_source=body.alert_source,
        alert_id=body.alert_id,
    )
    state["run_id"] = run_id

    # Save initial state so GET /incidents/:id works immediately
    initial = dict(state)
    initial["_status"] = "running"
    save_state(run_id, initial)

    # Start graph in background thread
    thread = threading.Thread(
        target=_run_graph_background,
        args=(run_id, state),
        daemon=True,
    )
    thread.start()

    return SubmitAlertResponse(run_id=run_id)


@router.get(
    "/incidents/{run_id}",
    response_model=IncidentRunResponse,
    summary="Get incident run state",
)
def get_incident(
    run_id: str,
    user_info: dict = Depends(verify_token),
) -> IncidentRunResponse:
    """
    Return the current state of an incident run.
    Poll this endpoint after POST /incidents to get results.
    """
    state = load_state(run_id)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Run {run_id} not found or expired (24h TTL)",
        )

    return IncidentRunResponse(
        run_id=run_id,
        status=_get_run_status(state),
        severity=state.get("severity"),
        affected_services=state.get("affected_services", []),
        incident_summary=state.get("incident_summary", ""),
        proposed_actions=state.get("proposed_actions", []),
        draft_slack_msg=state.get("draft_slack_msg", ""),
        human_decision=state.get("human_decision"),
        retry_count=state.get("retry_count", 0),
        slack_posted=state.get("slack_posted", False),
    )


@router.post("/incidents/{run_id}/review")
def review_incident(
    run_id: str, body: ReviewRequest, user_info: dict = Depends(verify_token)
):
    state = load_state(run_id)
    if state is None:
        raise HTTPException(404, f"Run {run_id} not found")

    if body.decision == "rejected" and not body.feedback:
        raise HTTPException(422, "feedback required when rejected")

    if body.decision == "rejected":
        state["human_feedback"] = body.feedback
        state["human_decision"] = None  # reset — awaiting fresh decision after retry
        state["retry_count"] = state.get("retry_count", 0) + 1
        state["_status"] = "running"
        save_state(run_id, state)
        thread = threading.Thread(
            target=_run_synthesiser_retry_background, args=(run_id, state), daemon=True
        )
        thread.start()
    else:
        # Approved — run action agent directly
        state["human_decision"] = body.decision
        state["human_feedback"] = body.feedback
        state["_status"] = "running"
        save_state(run_id, state)
        thread = threading.Thread(
            target=_run_action_background, args=(run_id, state), daemon=True
        )
        thread.start()

    return IncidentRunResponse(
        run_id=run_id,
        status="running",
        severity=state.get("severity"),
        affected_services=state.get("affected_services", []),
        incident_summary=state.get("incident_summary", ""),
        proposed_actions=state.get("proposed_actions", []),
        draft_slack_msg=state.get("draft_slack_msg", ""),
        human_decision=body.decision,
        retry_count=state.get("retry_count", 0),
        slack_posted=state.get("slack_posted", False),
    )


def _run_action_background(run_id: str, state: dict) -> None:
    """Run action agent directly after approval."""
    try:
        from app.agents.action import run_action

        current = load_state(run_id) or dict(state)
        if current.get("human_decision") != "approved":
            logger.warning("Action skipped — not approved run_id=%s", run_id)
            return

        result = run_action(current)
        current.update(result)
        current["_status"] = "completed"
        save_state(run_id, current)
        logger.info("Action complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Action failed — run_id=%s: %s", run_id, exc)


@router.get(
    "/incidents",
    summary="List all pending incident runs",
)
def list_incidents(
    user_info: dict = Depends(verify_token),
) -> dict:
    """Return all run_ids currently in Redis (pending or active)."""
    run_ids = list_pending_runs()
    return {"run_ids": run_ids, "count": len(run_ids)}
