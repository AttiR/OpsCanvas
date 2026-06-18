"""
OpsCanvas — Synthesiser Agent
================================
Merges triage context and research findings into a structured
incident summary. Proposes immediate actions. Drafts the Slack message.

Input:  IncidentState (reads severity, affected_services, triage_reasoning,
                        runbooks_found, web_results, human_feedback)
Output: IncidentSummary (Pydantic) → written to state

Retry behaviour:
    When human_decision == "rejected", human_feedback contains the
    reason and edits. The Synthesiser is called again with the original
    context PLUS the human_feedback. retry_count is checked — max 3
    retries before the run is marked failed to prevent infinite loops.

Why the Synthesiser exists as a separate agent:
    Triage classifies. Researcher gathers. Synthesiser writes.
    Single-responsibility per agent makes each one independently
    testable and independently improvable. Changing the summary
    format does not require touching triage or research logic.
"""

import json
import logging

from langfuse import observe
from pydantic import ValidationError

from app.agents.models import IncidentSummary
from app.agents.parsing import parse_llm_json
from app.core.langfuse_tracing import annotate_node
from app.core.reliability import call_llm, max_feedback_loops
from app.graph.state import IncidentState

logger = logging.getLogger(__name__)

# Backward-compatible alias for tests and docs
MAX_RETRIES = 3  # overridden at runtime via max_feedback_loops()

SYNTHESISER_SYSTEM_PROMPT = """You are an expert SRE incident communications agent.

Your job is to synthesise triage and research context into a structured
incident summary that an on-call engineer can act on immediately.

Rules:
- Be specific. Use exact service names, error rates, and time windows.
- Cite runbook procedures when available.
- Proposed actions must be in priority order.
- Slack message must be under 400 characters.
- If human feedback is provided, address it directly.

Respond with a JSON object matching this exact schema:
{
  "incident_summary": "2-3 paragraph structured summary for stakeholders...",
  "proposed_actions": [
    "1. First immediate action",
    "2. Second action",
    "3. Third action"
  ],
  "draft_slack_msg": "🚨 P2 | payment-service | High error rate >5% for 5min. Runbook: check pod logs, scale deployment. Engineer notified. #incidents"
}

Slack message format: [severity emoji] [severity] | [service] | [one-line description]. [immediate action]. [status].
P1=🔴, P2=🟠, P3=🟡, P4=⚪

Respond ONLY with the JSON object."""


def _severity_emoji(severity: str | None) -> str:
    return {"P1": "🔴", "P2": "🟠", "P3": "🟡", "P4": "⚪"}.get(severity or "", "🟠")


def _build_context(state: IncidentState) -> str:
    """Build the full context string to pass to Claude."""
    parts: list[str] = []

    # Triage context
    parts.append("## Triage")
    parts.append(f"Severity: {state.get('severity')}")
    parts.append(f"Affected services: {', '.join(state.get('affected_services', []))}")
    parts.append(f"Reasoning: {state.get('triage_reasoning', '')}")

    # Runbook context
    runbooks = state.get("runbooks_found", [])
    if runbooks:
        parts.append("\n## Runbooks found")
        for rb in runbooks[:3]:
            parts.append(
                f"**{rb.get('title', 'Runbook')}** "
                f"(confidence: {rb.get('confidence', 0):.0%})"
            )
            parts.append(rb.get("answer", "")[:400])
    else:
        parts.append("\n## Runbooks\nNo relevant runbooks found in knowledge base.")

    # Web research context
    web = state.get("web_results", [])
    if web:
        parts.append("\n## Web research")
        for r in web[:3]:
            parts.append(f"- {r.get('title', '')} ({r.get('url', '')})")
            parts.append(f"  {r.get('content', '')[:200]}")

    # Human feedback (on retry)
    feedback = state.get("human_feedback")
    retry = state.get("retry_count", 0)
    if feedback and retry > 0:
        cap = max_feedback_loops()
        parts.append(f"\n## Human feedback (retry {retry}/{cap})")
        parts.append(f"The previous summary was rejected. Feedback: {feedback}")
        prev = state.get("incident_summary")
        if prev:
            parts.append("\n## Previous summary (rejected — rewrite this)")
            parts.append(prev)
            prev_actions = state.get("proposed_actions") or []
            if prev_actions:
                parts.append("\n## Previous proposed actions (rejected)")
                for i, action in enumerate(prev_actions, 1):
                    parts.append(f"{i}. {action}")
        parts.append(
            "Rewrite the incident summary and proposed actions to directly address "
            "the human feedback. Do not repeat the previous version verbatim."
        )

    return "\n\n".join(parts)


@observe(name="synthesiser")
def run_synthesiser(state: IncidentState) -> dict:
    """
    LangGraph node function.

    Args:
        state: Current IncidentState

    Returns:
        dict with keys: incident_summary, proposed_actions, draft_slack_msg, retry_count
    """
    retry = state.get("retry_count", 0)
    loop_cap = max_feedback_loops()

    if retry >= loop_cap:
        logger.error(
            "Max feedback loops (%d) reached for run_id=%s — escalating",
            loop_cap,
            state["run_id"],
        )
        return {
            "incident_summary": (
                f"Incident summary failed after {loop_cap} feedback loops. "
                "Operator escalation required."
            ),
            "proposed_actions": ["Manually review the incident alert"],
            "draft_slack_msg": (
                f"{_severity_emoji(state.get('severity'))} {state.get('severity')} | "
                "Manual review required — feedback loop cap reached"
            ),
            "retry_count": retry,
            "outcome": "escalated",
        }

    logger.info(
        "Synthesiser starting — run_id=%s retry=%d",
        state["run_id"],
        retry,
    )
    annotate_node("synthesiser", retry_count=retry)

    context = _build_context(state)

    response = call_llm(
        run_id=state["run_id"],
        node="synthesiser",
        system=SYNTHESISER_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": context}],
        max_tokens=1024,
    )

    raw_text = response.content[0].text.strip()
    logger.debug("Synthesiser raw: %s", raw_text[:200])

    try:
        data = parse_llm_json(raw_text)
        result = IncidentSummary(**data)
    except (json.JSONDecodeError, ValidationError) as exc:
        logger.error("Synthesiser validation failed: %s", exc)
        svc = ", ".join(state.get("affected_services", ["unknown"]))
        sev = state.get("severity", "P2")
        result = IncidentSummary(
            incident_summary=(
                f"Automated summary generation failed (retry {retry}). "
                f"Incident affecting {svc} at severity {sev}. "
                "Manual review required."
            ),
            proposed_actions=["Review alert manually", "Check service logs"],
            draft_slack_msg=(
                f"{_severity_emoji(sev)} {sev} | {svc} | "
                "Alert triggered — manual review required"
            ),
        )

    logger.info("Synthesiser complete — run_id=%s", state["run_id"])

    return {
        "incident_summary": result.incident_summary,
        "proposed_actions": result.proposed_actions,
        "draft_slack_msg": result.draft_slack_msg,
        "retry_count": retry,
    }
