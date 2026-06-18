"""
OpsCanvas — dead-letter queue for exhausted incidents
=====================================================
Failed or escalated incidents are persisted and operator-alerted — never dropped silently.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.audit.action_log import record_action_audit
from app.core.redis_store import _get_client

logger = logging.getLogger(__name__)

DLQ_KEY_PREFIX = "opscanvas:dlq:"
DLQ_INDEX_KEY = "opscanvas:dlq:index"
DLQ_TTL_SECONDS = 604_800  # 7 days


def _dlq_key(run_id: str) -> str:
    return f"{DLQ_KEY_PREFIX}{run_id}"


def push_to_dlq(run_id: str, state: dict[str, Any], reason: str) -> None:
    """Persist incident to DLQ and index for operator recovery."""
    payload = {
        "run_id": run_id,
        "reason": reason,
        "severity": state.get("severity"),
        "status": state.get("_status"),
        "retry_count": state.get("retry_count", 0),
        "state": state,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        client = _get_client()
        key = _dlq_key(run_id)
        client.setex(key, DLQ_TTL_SECONDS, json.dumps(payload, default=str))
        client.lpush(DLQ_INDEX_KEY, run_id)
        client.ltrim(DLQ_INDEX_KEY, 0, 999)
        logger.error("Incident pushed to DLQ — run_id=%s reason=%s", run_id, reason)
    except Exception as exc:
        logger.error("DLQ write failed — run_id=%s: %s", run_id, exc)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
def _post_operator_alert(webhook_url: str, body: dict[str, Any]) -> None:
    with httpx.Client(timeout=10) as client:
        response = client.post(
            webhook_url,
            content=json.dumps(body),
            headers={"Content-Type": "application/json"},
        )
        if response.status_code >= 500:
            response.raise_for_status()


def notify_operator(run_id: str, state: dict[str, Any], reason: str) -> None:
    """Fire a Slack alert for operators when an incident hits the DLQ."""
    webhook = os.environ.get("OPERATOR_SLACK_WEBHOOK_URL") or os.environ.get(
        "SLACK_WEBHOOK_URL", ""
    )
    if not webhook:
        logger.warning(
            "No operator Slack webhook — skipping DLQ alert run_id=%s", run_id
        )
        return

    severity = state.get("severity", "?")
    summary = (state.get("incident_summary") or state.get("_error") or reason)[:500]
    payload = {
        "text": f"🚨 OpsCanvas DLQ — {severity} incident requires operator attention",
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "🚨 OpsCanvas — incident dead-lettered",
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Run ID:* `{run_id}`\n"
                        f"*Severity:* {severity}\n"
                        f"*Reason:* {reason}\n"
                        f"*Retries:* {state.get('retry_count', 0)}\n\n"
                        f"{summary}"
                    ),
                },
            },
        ],
    }
    try:
        _post_operator_alert(webhook, payload)
        logger.info("Operator DLQ alert sent — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Operator DLQ alert failed — run_id=%s: %s", run_id, exc)


def dead_letter_incident(
    run_id: str, state: dict[str, Any], reason: str
) -> dict[str, Any]:
    """Push to DLQ, notify operators, return updated state."""
    push_to_dlq(run_id, state, reason)
    notify_operator(run_id, state, reason)
    record_action_audit(
        {**state, "run_id": run_id, "_error": reason},
        "escalate",
        extra_payload={"reason": reason},
    )
    return {
        **state,
        "_status": "escalated",
        "outcome": "escalated",
        "_error": reason,
    }
