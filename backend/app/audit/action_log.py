"""
OpsCanvas — immutable action audit log (Layer 7)
=================================================
Append-only Redis list per incident. Every production action names who did it.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.audit.redact import redact
from app.core.langfuse_tracing import annotate_audit_metadata
from app.core.redis_store import _get_client, run_state_ttl_seconds

logger = logging.getLogger(__name__)

AUDIT_KEY_PREFIX = "opscanvas:audit:"


def _audit_key(incident_id: str) -> str:
    return f"{AUDIT_KEY_PREFIX}{incident_id}"


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _action_payload(state: dict[str, Any], action: str) -> dict[str, Any]:
    """Build a minimal payload per action type before redaction."""
    if action == "slack_post":
        return {
            "severity": state.get("severity"),
            "affected_services": state.get("affected_services", []),
            "incident_summary": state.get("incident_summary", "")[:500],
            "proposed_actions": (state.get("proposed_actions") or [])[:5],
            "slack_posted": state.get("slack_posted"),
        }
    if action == "auto_close":
        return {
            "severity": state.get("severity"),
            "affected_services": state.get("affected_services", []),
            "triage_reasoning": (state.get("triage_reasoning") or "")[:500],
            "triage_confidence": state.get("triage_confidence"),
        }
    if action == "escalate":
        return {
            "severity": state.get("severity"),
            "reason": state.get("_error"),
            "retry_count": state.get("retry_count", 0),
            "outcome": state.get("outcome"),
        }
    if action in ("review_approved", "review_rejected"):
        return {
            "decision": action.replace("review_", ""),
            "feedback": (state.get("human_feedback") or "")[:500],
            "retry_count": state.get("retry_count", 0),
        }
    return {"detail": action}


def record_action_audit(
    state: dict[str, Any],
    action: str,
    *,
    approver: str | None = None,
    extra_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Append one immutable audit entry for an incident action.

    Args:
        state: Incident state dict (run_id required)
        action: slack_post | escalate | auto_close | review_approved | review_rejected
        approver: Google Auth ``sub`` or ``system``
        extra_payload: Optional fields merged into payload before redaction
    """
    incident_id = state.get("run_id") or state.get("incident_id")
    if not incident_id:
        logger.error("Audit skipped — no incident_id in state action=%s", action)
        return {}

    resolved_approver = (
        approver
        or state.get("approver_sub")
        or ("system" if action == "auto_close" else "unknown")
    )

    payload = _action_payload(state, action)
    if extra_payload:
        payload = {**payload, **extra_payload}
    payload = redact(payload)

    entry: dict[str, Any] = {
        "incident_id": incident_id,
        "action": action,
        "payload": payload,
        "approver": resolved_approver,
        "severity": state.get("severity"),
        "ts": _utcnow_iso(),
    }
    if state.get("approver_email"):
        entry["approver_email"] = redact(state["approver_email"])

    try:
        client = _get_client()
        key = _audit_key(incident_id)
        client.rpush(key, json.dumps(entry, default=str))
        client.expire(key, run_state_ttl_seconds())
        logger.info(
            "Audit recorded — incident=%s action=%s approver=%s",
            incident_id,
            action,
            resolved_approver,
        )
    except Exception as exc:
        logger.error("Audit write failed — incident=%s: %s", incident_id, exc)

    annotate_audit_metadata(
        approver=resolved_approver,
        audit_action=action,
        incident_id=incident_id,
    )
    return entry


def list_audit_entries(incident_id: str) -> list[dict[str, Any]]:
    """Return all audit entries for an incident (oldest first)."""
    try:
        client = _get_client()
        raw_items = client.lrange(_audit_key(incident_id), 0, -1)
        entries = []
        for raw in raw_items or []:
            try:
                entries.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
        return entries
    except Exception as exc:
        logger.error("Audit read failed — incident=%s: %s", incident_id, exc)
        return []
