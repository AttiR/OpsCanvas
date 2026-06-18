"""
OpsCanvas — Action Agent
==========================
Posts approved incident summary to Slack using Block Kit formatting.
Creates a rich, structured message that on-call engineers can act on.

Input:  IncidentState (reads severity, incident_summary, proposed_actions,
                        draft_slack_msg, affected_services)
Output: dict with slack_posted: bool

Slack Block Kit layout:
    Header block  — severity emoji + incident title
    Section block — incident summary
    Divider
    Fields block  — severity, affected services, retry count
    Section block — proposed actions (numbered list)
    Divider
    Context block — powered by OpsCanvas + timestamp

Why Block Kit over plain text:
    Block Kit renders as structured cards in Slack — scannable
    under pressure. Plain text is a wall. On-call engineers at 2am
    need structure, not prose.

Error handling:
    Slack webhook failures are logged but never raise.
    The incident run is marked completed regardless.
    A Slack failure is not a reason to lose the incident context.
"""

import json
import logging
import os
from datetime import datetime, timezone

import httpx
from langfuse import observe
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.audit.action_log import record_action_audit
from app.core.langfuse_tracing import annotate_node
from app.core.reliability import is_transient_http_status, node_timeout_seconds
from app.core.redis_store import is_slack_sent, mark_slack_sent
from app.graph.state import IncidentState
from app.guardrails.action_auth import authorize_action
from app.guardrails.errors import GuardrailError
from app.guardrails.slack_output import validate_slack_payload

logger = logging.getLogger(__name__)

SLACK_TIMEOUT = 10  # seconds — capped by NODE_TIMEOUT_SECONDS at call site


def _is_transient_slack_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return is_transient_http_status(exc.response.status_code)
    return False


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception(_is_transient_slack_error),
    reraise=True,
)
def _post_slack_request(webhook_url: str, payload: dict) -> None:
    timeout = min(SLACK_TIMEOUT, int(node_timeout_seconds()))
    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            webhook_url,
            content=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()


def _severity_color(severity: str | None) -> str:
    """Slack attachment colour for severity level."""
    return {
        "P1": "#FF0000",  # red
        "P2": "#FF8C00",  # orange
        "P3": "#FFD700",  # yellow
        "P4": "#36A64F",  # green
    }.get(severity or "", "#FF8C00")


def _severity_emoji(severity: str | None) -> str:
    return {
        "P1": "🔴",
        "P2": "🟠",
        "P3": "🟡",
        "P4": "⚪",
    }.get(severity or "", "🟠")


def _build_slack_blocks(state: IncidentState) -> list[dict]:
    """
    Build Slack Block Kit message for the approved incident summary.
    Designed for maximum scannability under pressure.
    """
    severity = state.get("severity", "P2")
    services = ", ".join(state.get("affected_services", ["unknown"]))
    summary = state.get("incident_summary", "No summary available.")
    actions = state.get("proposed_actions", [])
    run_id = state.get("run_id", "")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    emoji = _severity_emoji(severity)

    # Format actions as numbered list
    actions_text = "\n".join(
        f"{i + 1}. {action}" for i, action in enumerate(actions[:5])
    )

    blocks = [
        # Header
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{emoji} {severity} Incident — {services}",
            },
        },
        # Summary
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": summary[:2900],  # Slack block text limit
            },
        },
        {"type": "divider"},
        # Severity + services fields
        {
            "type": "section",
            "fields": [
                {
                    "type": "mrkdwn",
                    "text": f"*Severity*\n{emoji} {severity}",
                },
                {
                    "type": "mrkdwn",
                    "text": f"*Affected Services*\n{services}",
                },
            ],
        },
        # Proposed actions
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Proposed Actions*\n{actions_text or 'No actions proposed.'}",
            },
        },
        {"type": "divider"},
        # Footer context
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        f"Posted by *OpsCanvas* · "
                        f"Run ID: `{run_id[:8]}` · "
                        f"{now} · "
                        f"Human-approved ✓"
                    ),
                }
            ],
        },
    ]

    return blocks


def post_to_slack(state: IncidentState) -> bool:
    """
    Post incident summary to Slack via webhook.

    Returns:
        True if posted successfully, False on any error.
    """
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "")
    if not webhook_url:
        logger.warning("SLACK_WEBHOOK_URL not set — skipping Slack post")
        return False

    blocks = _build_slack_blocks(state)
    severity = state.get("severity", "P2")

    payload = {
        "text": f"{_severity_emoji(severity)} {severity} Incident — {', '.join(state.get('affected_services', ['unknown']))}",
        "blocks": blocks,
        "attachments": [{"color": _severity_color(severity)}],
    }

    try:
        validate_slack_payload(payload)
    except GuardrailError as exc:
        logger.error(
            "Slack payload blocked by guardrail — run_id=%s: %s",
            state.get("run_id"),
            exc,
        )
        return False

    try:
        _post_slack_request(webhook_url, payload)
        logger.info(
            "Slack post OK — run_id=%s severity=%s",
            state.get("run_id"),
            severity,
        )
        return True

    except httpx.TimeoutException:
        logger.error("Slack post timed out — run_id=%s", state.get("run_id"))
        return False
    except httpx.HTTPStatusError as exc:
        logger.error(
            "Slack post failed %s — run_id=%s",
            exc.response.status_code,
            state.get("run_id"),
        )
        return False
    except Exception as exc:
        logger.error("Slack post error — run_id=%s: %s", state.get("run_id"), exc)
        return False


@observe(name="action")
def run_action(state: IncidentState) -> dict:
    """
    LangGraph node function — Action agent.

    Args:
        state: Current IncidentState (must be approved)

    Returns:
        dict with slack_posted: bool
    """
    logger.info("Action agent starting — run_id=%s", state.get("run_id"))
    annotate_node("action", severity=state.get("severity"))

    run_id = state.get("run_id", "")
    if is_slack_sent(run_id):
        logger.info("Slack already sent — idempotent skip run_id=%s", run_id)
        return {"slack_posted": True}

    authorize_action(state, tool="slack")
    posted = post_to_slack(state)
    if posted:
        mark_slack_sent(run_id)
        record_action_audit(state, "slack_post")

    logger.info(
        "Action agent complete — run_id=%s slack_posted=%s",
        state.get("run_id"),
        posted,
    )

    return {"slack_posted": posted}
