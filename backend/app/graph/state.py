"""
OpsCanvas — Incident State
===========================
The single TypedDict passed between every node in the LangGraph graph.
Each agent reads from and writes to its own section only.

Flow:
    alert arrives → IncidentState created (mostly None/empty)
    Triage agent   → writes: severity, affected_services, triage_reasoning
    Researcher     → writes: runbooks_found, web_results
    Synthesiser    → writes: incident_summary, proposed_actions, draft_slack_msg
    Human review   → writes: human_decision, human_feedback
    Action agent   → writes: slack_posted

Why TypedDict:
    LangGraph requires TypedDict for state. This gives us a typed object
    at every node — inspectable, debuggable, testable. Every state
    transition is explicit. No hidden agent memory.
"""

from typing import Any, Literal, TypedDict


class IncidentState(TypedDict):
    # ── Input ─────────────────────────────────────────────────────
    # Set once when the incident run is created. Never modified.
    alert_id: str
    alert_source: Literal["cloudwatch", "pagerduty", "manual"]
    alert_payload: dict[str, Any]  # raw alert JSON — varies by source

    # ── Triage output ─────────────────────────────────────────────
    # Written by the Triage agent. Read by Researcher + Synthesiser.
    severity: Literal["P1", "P2", "P3", "P4"] | None
    affected_services: list[str]
    triage_reasoning: str  # why the agent chose this severity

    # ── Research output ───────────────────────────────────────────
    # Written by the Researcher agent. Read by Synthesiser.
    runbooks_found: list[dict]  # from Sourciq: [{title, answer, citations}]
    web_results: list[dict]  # from Tavily:  [{title, url, content}]

    # ── Synthesis output ──────────────────────────────────────────
    # Written by the Synthesiser. Read by Human Review + Action agent.
    incident_summary: str
    proposed_actions: list[str]
    draft_slack_msg: str

    # ── Human review ──────────────────────────────────────────────
    # Written by the human via the React UI.
    # Graph pauses at this node until human_decision is set.
    human_decision: Literal["approved", "rejected"] | None
    human_feedback: str | None  # rejection reason, or edit notes

    # ── Action output ─────────────────────────────────────────────
    # Written by the Action agent after approval.
    slack_posted: bool

    # ── Metadata ──────────────────────────────────────────────────
    run_id: str  # UUID — used as Redis key for state persistence
    retry_count: int  # incremented on each Synthesiser retry (max 3)
