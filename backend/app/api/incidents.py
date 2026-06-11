"""
OpsCanvas — Incidents API Router (Day 5 update)
==================================================
Changes from Day 4:
  - 3 lifetime runs per Google account enforced via Redis quota
  - GET /api/incidents returns quota info
  - POST /api/incidents returns runs_remaining in response
  - GET /api/quota — check remaining runs without submitting
  - 429 response with clear message when quota exceeded
"""

import logging
import threading
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.core.redis_store import load_state, save_state, list_pending_runs
from app.core.run_quota import check_and_increment, get_remaining, MAX_RUNS
from app.graph.builder import build_graph, create_initial_state

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer()


# ── Auth ──────────────────────────────────────────────────────────


def verify_token(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> dict:
    """Verify Google id_token. Returns user info dict."""
    import os
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request as GoogleRequest
    import requests as req

    token = credentials.credentials
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "")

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
            detail="Invalid or expired token",
        )


# ── Request / Response models ─────────────────────────────────────


class SubmitAlertRequest(BaseModel):
    alert_source: Literal["cloudwatch", "pagerduty", "manual"] = "manual"
    alert_payload: dict = Field(description="Raw alert JSON")
    alert_id: str | None = None


class SubmitAlertResponse(BaseModel):
    run_id: str
    status: str = "running"
    runs_used: int
    runs_remaining: int
    runs_limit: int = MAX_RUNS
    message: str


class ReviewRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    feedback: str | None = None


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


class QuotaResponse(BaseModel):
    runs_used: int
    runs_remaining: int
    runs_limit: int = MAX_RUNS
    email: str


# ── Background execution ──────────────────────────────────────────


def _run_graph_background(run_id: str, state: dict) -> None:
    """Execute graph in background thread (initial alert → human review pause)."""
    try:
        graph = build_graph()
        graph.invoke(dict(state))

        # human_review saves awaiting_review to Redis — do not overwrite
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

        if current.get("_status") == "completed":
            logger.info("Retry skipped — already completed run_id=%s", run_id)
            return
        if current.get("human_decision") == "approved":
            logger.info("Retry skipped — already approved run_id=%s", run_id)
            return

        current.update(run_synthesiser(current))
        save_state(run_id, current)
        run_human_review(current)
        logger.info("Synthesiser retry complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Synthesiser retry failed — run_id=%s: %s", run_id, exc)
        try:
            current = load_state(run_id) or {}
            current["_status"] = "failed"
            current["_error"] = str(exc)
            save_state(run_id, current)
        except Exception:
            pass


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
        try:
            current = load_state(run_id) or {}
            current["_status"] = "failed"
            current["_error"] = str(exc)
            save_state(run_id, current)
        except Exception:
            pass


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


@router.get(
    "/quota",
    response_model=QuotaResponse,
    summary="Check remaining runs for this account",
)
def get_quota(user_info: dict = Depends(verify_token)) -> QuotaResponse:
    """
    Returns how many incident runs this account has remaining.
    Use this to show the quota indicator in the UI before submitting.
    """
    sub = user_info.get("sub", "")
    email = user_info.get("email", "unknown")
    used = MAX_RUNS - get_remaining(sub)
    remaining = get_remaining(sub)

    return QuotaResponse(
        runs_used=used,
        runs_remaining=remaining,
        email=email,
    )


@router.post(
    "/incidents",
    response_model=SubmitAlertResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit alert — starts incident pipeline",
)
def submit_alert(
    body: SubmitAlertRequest,
    user_info: dict = Depends(verify_token),
) -> SubmitAlertResponse:
    """
    Start a new incident run. Enforces 3 lifetime runs per Google account.
    Returns 429 with clear message when quota exceeded.
    """
    sub = user_info.get("sub", "")
    email = user_info.get("email", "unknown")

    # Enforce quota — raises 429 if exceeded
    runs_used = check_and_increment(sub, email)
    remaining = max(0, MAX_RUNS - runs_used)

    run_id = str(uuid.uuid4())
    logger.info(
        "Incident run %d/%d — run_id=%s email=%s",
        runs_used,
        MAX_RUNS,
        run_id,
        email,
    )

    state = create_initial_state(
        alert_payload=body.alert_payload,
        alert_source=body.alert_source,
        alert_id=body.alert_id,
    )
    state["run_id"] = run_id

    initial = dict(state)
    initial["_status"] = "running"
    save_state(run_id, initial)

    thread = threading.Thread(
        target=_run_graph_background,
        args=(run_id, state),
        daemon=True,
    )
    thread.start()

    return SubmitAlertResponse(
        run_id=run_id,
        runs_used=runs_used,
        runs_remaining=remaining,
        message=(
            f"Incident run started. "
            f"You have {remaining} run{'s' if remaining != 1 else ''} remaining."
            if remaining > 0
            else "Incident run started. This was your last run."
        ),
    )


@router.get(
    "/incidents/{run_id}",
    response_model=IncidentRunResponse,
    summary="Get incident run state",
)
def get_incident(
    run_id: str,
    user_info: dict = Depends(verify_token),
) -> IncidentRunResponse:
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


@router.post(
    "/incidents/{run_id}/review",
    response_model=IncidentRunResponse,
    summary="Submit human approval or rejection",
)
def review_incident(
    run_id: str,
    body: ReviewRequest,
    user_info: dict = Depends(verify_token),
) -> IncidentRunResponse:
    if body.decision == "rejected" and not body.feedback:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="feedback is required when decision is 'rejected'",
        )

    state = load_state(run_id)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Run {run_id} not found or expired",
        )

    current_status = _get_run_status(state)
    if current_status not in ("awaiting_review", "running"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Run {run_id} is '{current_status}' — cannot review",
        )

    if body.decision == "rejected":
        state["human_feedback"] = body.feedback
        state["human_decision"] = None  # reset — awaiting fresh decision after retry
        state["retry_count"] = state.get("retry_count", 0) + 1
        state["_status"] = "running"
        save_state(run_id, state)
        thread = threading.Thread(
            target=_run_synthesiser_retry_background,
            args=(run_id, state),
            daemon=True,
        )
    else:
        state["human_decision"] = body.decision
        state["human_feedback"] = body.feedback
        state["_status"] = "running"
        save_state(run_id, state)
        thread = threading.Thread(
            target=_run_action_background,
            args=(run_id, state),
            daemon=True,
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


@router.get(
    "/incidents",
    summary="List all pending incident runs",
)
def list_incidents(user_info: dict = Depends(verify_token)) -> dict:
    run_ids = list_pending_runs()
    return {"run_ids": run_ids, "count": len(run_ids)}
