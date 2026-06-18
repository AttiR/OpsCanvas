"""
OpsCanvas — Incidents API Router (Day 5 update)
==================================================
Changes from Day 4:
  - 5 lifetime runs per Google account enforced via Redis quota
  - GET /api/incidents returns quota info
  - POST /api/incidents returns runs_remaining in response
  - GET /api/quota — check remaining runs without submitting
  - 429 response with clear message when quota exceeded
"""

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.audit.action_log import list_audit_entries, record_action_audit
from app.core.async_runner import dispatch_background
from app.core.approval_ttl import (
    approval_ttl_hours,
    expire_pending_approval,
    is_approval_expired,
)
from app.core.cost_meter import cost_from_state
from app.core.reliability import max_feedback_loops
from app.core.redis_store import load_state, save_state, list_pending_runs
from app.core.run_quota import (
    check_and_increment,
    get_remaining,
    get_run_limit,
    MAX_RUNS,
)
from app.graph.builder import create_initial_state
from app.guardrails.alert_schema import validate_alert_payload
from app.guardrails.errors import GuardrailError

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
    pipeline_phase: str | None = None
    severity: str | None
    affected_services: list[str]
    incident_summary: str
    proposed_actions: list[str]
    draft_slack_msg: str
    human_decision: str | None
    retry_count: int
    slack_posted: bool
    total_cost_usd: float = 0.0
    node_costs: dict = Field(default_factory=dict)


class QuotaResponse(BaseModel):
    runs_used: int
    runs_remaining: int
    runs_limit: int = MAX_RUNS
    email: str


class AuditEntryResponse(BaseModel):
    incident_id: str
    action: str
    payload: dict = Field(default_factory=dict)
    approver: str
    severity: str | None = None
    approver_email: str | None = None
    ts: str


class IncidentAuditResponse(BaseModel):
    run_id: str
    entries: list[AuditEntryResponse]
    count: int


def _get_run_status(state: dict) -> str:
    """Derive human-readable status from state dict."""
    if state.get("_status") == "escalated" or state.get("outcome") == "escalated":
        return "escalated"
    if state.get("_status") == "expired":
        return "expired"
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


def _is_feedback_loop_escalation(state: dict) -> bool:
    """True when escalated because human rejected too many times — not retryable."""
    err = state.get("_error") or ""
    if "max_feedback_loops" in err:
        return True
    if state.get("_pipeline_phase") == "escalate" and not err.startswith(
        "action_failed"
    ):
        return state.get("retry_count", 0) >= max_feedback_loops()
    return False


def _can_retry_slack_action(state: dict) -> bool:
    """Approve again when Slack/action failed but feedback-loop cap was not hit."""
    if state.get("slack_posted"):
        return False
    if _is_feedback_loop_escalation(state):
        return False
    status = _get_run_status(state)
    return status in ("failed", "escalated", "running")


def _to_incident_response(run_id: str, state: dict) -> IncidentRunResponse:
    costs = cost_from_state(state)
    return IncidentRunResponse(
        run_id=run_id,
        status=_get_run_status(state),
        pipeline_phase=state.get("_pipeline_phase"),
        severity=state.get("severity"),
        affected_services=state.get("affected_services", []),
        incident_summary=state.get("incident_summary", ""),
        proposed_actions=state.get("proposed_actions", []),
        draft_slack_msg=state.get("draft_slack_msg", ""),
        human_decision=state.get("human_decision"),
        retry_count=state.get("retry_count", 0),
        slack_posted=state.get("slack_posted", False),
        total_cost_usd=costs["total_cost_usd"],
        node_costs=costs["node_costs"],
    )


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
    limit = get_run_limit(email)
    remaining = get_remaining(sub, email)
    used = limit - remaining

    return QuotaResponse(
        runs_used=used,
        runs_remaining=remaining,
        runs_limit=limit,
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
    Start a new incident run. Enforces 5 lifetime runs per Google account.
    Returns 429 with clear message when quota exceeded.
    """
    sub = user_info.get("sub", "")
    email = user_info.get("email", "unknown")

    try:
        validate_alert_payload(body.alert_payload)
    except GuardrailError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    # Enforce quota — raises 429 if exceeded
    runs_used = check_and_increment(sub, email)
    limit = get_run_limit(email)
    remaining = max(0, limit - runs_used)

    run_id = str(uuid.uuid4())
    logger.info(
        "Incident run %d/%d — run_id=%s email=%s",
        runs_used,
        limit,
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
    initial["_pipeline_phase"] = "triage"
    initial["_cost_usd"] = 0.0
    initial["_cost_breakdown"] = {}
    save_state(run_id, initial)

    dispatch_background("run_graph", run_id)

    return SubmitAlertResponse(
        run_id=run_id,
        runs_used=runs_used,
        runs_remaining=remaining,
        runs_limit=limit,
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
            detail=(
                f"Run {run_id} not found or expired "
                f"(approval window: {approval_ttl_hours()}h)"
            ),
        )
    if is_approval_expired(state):
        state = expire_pending_approval(run_id, state)
        save_state(run_id, state)
    return _to_incident_response(run_id, state)


@router.get(
    "/incidents/{run_id}/audit",
    response_model=IncidentAuditResponse,
    summary="Immutable action audit log for an incident",
)
def get_incident_audit(
    run_id: str,
    user_info: dict = Depends(verify_token),
) -> IncidentAuditResponse:
    """Who approved what, and when — append-only audit trail."""
    state = load_state(run_id)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Run {run_id} not found or expired",
        )

    entries = list_audit_entries(run_id)
    return IncidentAuditResponse(
        run_id=run_id,
        entries=[AuditEntryResponse(**e) for e in entries],
        count=len(entries),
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

    if is_approval_expired(state):
        state = expire_pending_approval(run_id, state)
        save_state(run_id, state)
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=state.get("_error", "Approval window expired"),
        )

    current_status = _get_run_status(state)
    if body.decision == "approved" and _can_retry_slack_action(state):
        approver_sub = user_info.get("sub", "")
        approver_email = user_info.get("email", "")
        state["approver_sub"] = approver_sub
        state["approver_email"] = approver_email
        state["human_decision"] = "approved"
        state["human_feedback"] = body.feedback
        state.pop("outcome", None)
        state.pop("_error", None)
        state["_status"] = "running"
        state["_pipeline_phase"] = "action"
        record_action_audit(state, "review_approved", approver=approver_sub)
        save_state(run_id, state)
        dispatch_background("run_action", run_id)
        return _to_incident_response(run_id, state)

    if current_status not in ("awaiting_review", "running"):
        if body.decision == "approved" and _is_feedback_loop_escalation(state):
            detail = (
                f"Run {run_id} exhausted feedback retries — operator review required"
            )
        elif body.decision == "approved" and state.get("slack_posted"):
            detail = f"Run {run_id} already completed — Slack was posted"
        else:
            detail = f"Run {run_id} is '{current_status}' — cannot review"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )

    approver_sub = user_info.get("sub", "")
    approver_email = user_info.get("email", "")
    state["approver_sub"] = approver_sub
    state["approver_email"] = approver_email

    if body.decision == "rejected":
        new_retry = state.get("retry_count", 0) + 1
        state["human_feedback"] = body.feedback
        state["human_decision"] = None
        state["retry_count"] = new_retry
        record_action_audit(state, "review_rejected", approver=approver_sub)

        if new_retry >= max_feedback_loops():
            state["_status"] = "escalated"
            state["outcome"] = "escalated"
            state["_pipeline_phase"] = "escalate"
            save_state(run_id, state)
            dispatch_background("run_escalate", run_id)
            return _to_incident_response(run_id, state)

        state["_status"] = "running"
        state["_pipeline_phase"] = "synthesiser"
        state.pop("_awaiting_review_since", None)
        save_state(run_id, state)
        dispatch_background("run_synthesiser_retry", run_id)
    else:
        state["human_decision"] = body.decision
        state["human_feedback"] = body.feedback
        state["_status"] = "running"
        state["_pipeline_phase"] = "action"
        record_action_audit(state, "review_approved", approver=approver_sub)
        save_state(run_id, state)
        dispatch_background("run_action", run_id)

    return _to_incident_response(
        run_id,
        {**state, "human_decision": body.decision},
    )


@router.get(
    "/incidents",
    summary="List all pending incident runs",
)
def list_incidents(user_info: dict = Depends(verify_token)) -> dict:
    run_ids = list_pending_runs()
    return {"run_ids": run_ids, "count": len(run_ids)}
