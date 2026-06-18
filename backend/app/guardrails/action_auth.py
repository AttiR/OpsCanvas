"""③ Action authorization — no external action without approval."""

from __future__ import annotations

from typing import Any

from app.guardrails.audit import log_guardrail
from app.guardrails.errors import GuardrailError
from app.guardrails.triage_abstain import is_auto_close_eligible

ALLOWED_ACTION_TOOLS = frozenset({"slack"})


def authorize_action(state: dict[str, Any], tool: str = "slack") -> None:
    """
    HARD CONSTRAINT: no Slack/escalation without human approval.

    P4 auto-close never reaches the action node in OpsCanvas; if it did,
    auto-close would be allowed without approval token.
    """
    if tool not in ALLOWED_ACTION_TOOLS:
        log_guardrail("action_tool_denied", state, tool=tool)
        raise GuardrailError(
            f"action node may only call: {sorted(ALLOWED_ACTION_TOOLS)}"
        )

    if is_auto_close_eligible(state):
        return

    if state.get("human_decision") != "approved":
        log_guardrail("action_without_approval", state, tool=tool)
        raise GuardrailError("action attempted without human approval")
