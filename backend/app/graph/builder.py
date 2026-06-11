"""
OpsCanvas — LangGraph State Machine (Day 2 update)
=====================================================
Replaces Day 1 placeholder nodes with:
  - Real Synthesiser agent
  - Real human_review interrupt node with Redis persistence
  - Reject → retry feedback loop

Changes from Day 1:
  run_synthesiser  → real implementation (app/agents/synthesiser.py)
  run_human_review → real interrupt node (saves to Redis, raises interrupt)
  route_after_triage → unchanged
  route_after_review → unchanged (same logic, now handles real decisions)

LangGraph interrupt pattern:
    1. Synthesiser writes summary to state
    2. human_review saves state to Redis, then calls interrupt()
    3. Lambda invocation terminates — graph is paused
    4. Human reviews via React UI, calls POST /incidents/:id/review
    5. FastAPI loads state from Redis, resumes graph with decision
    6. route_after_review routes to action or synthesiser
"""

import logging
import uuid
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.triage import run_triage
from app.agents.researcher import run_researcher
from app.agents.synthesiser import run_synthesiser
from app.core.redis_store import load_state, save_state
from app.graph.state import IncidentState

logger = logging.getLogger(__name__)

NEXT_PIPELINE_PHASE = {
    "triage": "researcher",
    "researcher": "synthesiser",
    "synthesiser": "human_review",
}


def _persist_pipeline_progress(
    run_id: str,
    state: IncidentState,
    phase: str,
    updates: dict | None = None,
) -> None:
    """Write agent progress to Redis so polling clients see the active phase."""
    existing = load_state(run_id) or {}
    current = {**existing, **dict(state)}
    if updates:
        current.update(updates)

    if existing.get("_status") == "awaiting_review":
        return

    current["_pipeline_phase"] = phase
    if current.get("severity") == "P4":
        current["_status"] = "completed"
    elif existing.get("_status") != "awaiting_review":
        current["_status"] = "running"
    save_state(run_id, current)


def _with_checkpoint(phase: str, fn):
    """Wrap a graph node to checkpoint phase before and after execution."""

    def wrapped(state: IncidentState) -> dict:
        run_id = state["run_id"]
        _persist_pipeline_progress(run_id, state, phase)

        updates = fn(state)

        saved = load_state(run_id) or {}
        if saved.get("_status") in ("awaiting_review", "completed"):
            return updates

        next_phase = NEXT_PIPELINE_PHASE.get(phase, phase)
        _persist_pipeline_progress(run_id, state, next_phase, updates)
        return updates

    return wrapped


# ── Human review node — real interrupt ───────────────────────────


def run_human_review(state: IncidentState) -> dict:
    """
    Human review node.
    Saves state to Redis with status='awaiting_review'.
    The graph then ends — FastAPI's /review endpoint
    resumes by calling the action node directly.
    """
    run_id = state["run_id"]
    logger.info("Human review — saving state run_id=%s", run_id)

    existing = load_state(run_id) or {}
    if existing.get("human_decision") == "approved":
        logger.info("Human review skipped — already approved run_id=%s", run_id)
        return {
            "human_decision": existing.get("human_decision"),
            "human_feedback": existing.get("human_feedback"),
        }
    if existing.get("_status") == "completed":
        logger.info("Human review skipped — already completed run_id=%s", run_id)
        return {
            "human_decision": existing.get("human_decision"),
            "human_feedback": existing.get("human_feedback"),
        }

    # Merge Redis state so we never clobber a concurrent approval
    current = {**existing, **dict(state)}
    current["_status"] = "awaiting_review"
    save_state(run_id, current)

    # Return current state unchanged — graph ends here
    # FastAPI /review endpoint will call run_action directly
    return {
        "human_decision": state.get("human_decision"),
        "human_feedback": state.get("human_feedback"),
    }


# ── Action placeholder (Day 3) ────────────────────────────────────


def run_action(state: IncidentState) -> dict:
    """Placeholder — Slack post implemented in Day 3."""
    logger.info("Action placeholder — run_id=%s", state["run_id"])
    return {"slack_posted": False}


# ── Conditional edges ─────────────────────────────────────────────


def route_after_triage(state: IncidentState) -> str:
    """P4 → END (auto-close). P1/P2/P3 → researcher."""
    from langgraph.graph import END

    severity = state.get("severity")
    if severity == "P4":
        logger.info("P4 — auto-closing run_id=%s", state["run_id"])
        return END
    return "researcher"


def route_after_review(state: IncidentState) -> str:
    """approved → action. rejected → synthesiser (with feedback)."""
    decision = state.get("human_decision")
    retry_count = state.get("retry_count", 0)

    from app.agents.synthesiser import MAX_RETRIES

    if decision == "approved":
        return "action"
    if retry_count >= MAX_RETRIES:
        logger.warning(
            "Max retries reached — forcing action run_id=%s",
            state["run_id"],
        )
        return "action"
    return "synthesiser"


# ── Graph builder ─────────────────────────────────────────────────


def build_graph():
    """
    Assemble and compile the LangGraph StateGraph.
    Day 2: replaces placeholder synthesiser and human_review with
    real implementations.
    """
    graph = StateGraph(IncidentState)

    # Nodes — checkpoints persist phase to Redis for production polling
    graph.add_node("triage", _with_checkpoint("triage", run_triage))
    graph.add_node("researcher", _with_checkpoint("researcher", run_researcher))
    graph.add_node("synthesiser", _with_checkpoint("synthesiser", run_synthesiser))
    graph.add_node("human_review", _with_checkpoint("human_review", run_human_review))
    graph.add_node("action", _with_checkpoint("action", run_action))

    # Entry
    graph.add_edge(START, "triage")

    # After triage: P4 auto-closes, rest continue
    graph.add_conditional_edges(
        "triage",
        route_after_triage,
        {"researcher": "researcher", END: END},
    )

    # Linear middle
    graph.add_edge("researcher", "synthesiser")
    graph.add_edge("synthesiser", "human_review")

    # Graph pauses here — engineer reviews via API.
    # Approve → action runs in FastAPI background thread.
    # Reject  → synthesiser retry runs in FastAPI background thread.
    graph.add_edge("human_review", END)

    # checkpointer=None here — we use Redis manually for Lambda compatibility
    # LangGraph's built-in checkpointers target asyncpg/SQLite which add
    # complexity on Lambda. Manual Redis persistence is explicit and testable.
    return graph.compile()


def create_initial_state(
    alert_payload: dict[str, Any],
    alert_source: str = "manual",
    alert_id: str | None = None,
) -> IncidentState:
    """Create a fresh IncidentState for a new incident run."""
    return IncidentState(
        alert_id=alert_id or str(uuid.uuid4()),
        alert_source=alert_source,
        alert_payload=alert_payload,
        severity=None,
        affected_services=[],
        triage_reasoning="",
        runbooks_found=[],
        web_results=[],
        incident_summary="",
        proposed_actions=[],
        draft_slack_msg="",
        human_decision=None,
        human_feedback=None,
        slack_posted=False,
        run_id=str(uuid.uuid4()),
        retry_count=0,
    )


# ── CLI ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--visualise", action="store_true")
    args = parser.parse_args()

    graph = build_graph()

    if args.visualise:
        try:
            png = graph.get_graph().draw_mermaid_png()
            with open("graph.png", "wb") as f:
                f.write(png)
            print("Graph saved to graph.png")
        except Exception:
            print(graph.get_graph().draw_mermaid())
    else:
        print("Graph compiled successfully")
