"""
OpsCanvas — LangGraph State Machine
======================================
Assembles the StateGraph from nodes and conditional edges.

Graph structure:
    START → triage → [P4: END | P1/P2/P3: researcher] → synthesiser
          → human_review → [approved: action | rejected: synthesiser]
          → action → END

Nodes:
    triage        — Triage agent (severity classification)
    researcher    — Researcher agent (Sourciq + Tavily)
    synthesiser   — Synthesiser agent (placeholder Day 1 — built Day 2)
    human_review  — Human interrupt node (placeholder Day 1 — built Day 2)
    action        — Action agent (placeholder Day 1 — built Day 3)

Edges:
    after_triage  — P4 → END, P1/P2/P3 → researcher
    after_review  — approved → action, rejected → synthesiser

Day 1 builds: triage + researcher nodes + conditional edge after triage.
Day 2 adds:   synthesiser + human_review + Redis persistence.
Day 3 adds:   action node (Slack post).
"""

import logging
import uuid
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.triage import run_triage
from app.agents.researcher import run_researcher
from app.graph.state import IncidentState

logger = logging.getLogger(__name__)


# ── Placeholder nodes (replaced in Day 2 and Day 3) ──────────────


def run_synthesiser(state: IncidentState) -> dict:
    """Placeholder — full implementation in Day 2."""
    logger.info("Synthesiser placeholder — run_id=%s", state["run_id"])
    return {
        "incident_summary": f"[Day 2] Summary for severity={state.get('severity')}",
        "proposed_actions": ["[Day 2] Actions will be generated here"],
        "draft_slack_msg": f"[Day 2] Slack message for {state.get('affected_services')}",
    }


def run_human_review(state: IncidentState) -> dict:
    """Placeholder — LangGraph interrupt implemented in Day 2."""
    logger.info("Human review placeholder — auto-approving for Day 1")
    return {
        "human_decision": "approved",
        "human_feedback": None,
    }


def run_action(state: IncidentState) -> dict:
    """Placeholder — Slack post implemented in Day 3."""
    logger.info("Action placeholder — run_id=%s", state["run_id"])
    return {"slack_posted": False}


# ── Conditional edges ─────────────────────────────────────────────


def route_after_triage(state: IncidentState) -> str:
    """
    P4 → END (auto-close, no human needed)
    P1/P2/P3 → researcher (full pipeline)
    """
    severity = state.get("severity")
    if severity == "P4":
        logger.info("P4 severity — auto-closing run_id=%s", state["run_id"])
        return END
    return "researcher"


def route_after_review(state: IncidentState) -> str:
    """
    approved → action (post to Slack)
    rejected → synthesiser (rewrite with feedback)
    """
    decision = state.get("human_decision")
    if decision == "approved":
        return "action"
    return "synthesiser"


# ── Graph builder ─────────────────────────────────────────────────


def build_graph() -> StateGraph:
    """
    Assemble and compile the LangGraph StateGraph.

    Returns:
        Compiled graph ready for .invoke() or .stream()
    """
    graph = StateGraph(IncidentState)

    # Add nodes
    graph.add_node("triage", run_triage)
    graph.add_node("researcher", run_researcher)
    graph.add_node("synthesiser", run_synthesiser)
    graph.add_node("human_review", run_human_review)
    graph.add_node("action", run_action)

    # Entry point
    graph.add_edge(START, "triage")

    # Conditional: P4 auto-closes, rest continue
    graph.add_conditional_edges(
        "triage",
        route_after_triage,
        {
            "researcher": "researcher",
            END: END,
        },
    )

    # Linear: researcher → synthesiser → human_review
    graph.add_edge("researcher", "synthesiser")
    graph.add_edge("synthesiser", "human_review")

    # Conditional: approved → action, rejected → synthesiser
    graph.add_conditional_edges(
        "human_review",
        route_after_review,
        {
            "action": "action",
            "synthesiser": "synthesiser",
        },
    )

    # Action → END
    graph.add_edge("action", END)

    return graph.compile()


def create_initial_state(
    alert_payload: dict[str, Any],
    alert_source: str = "manual",
    alert_id: str | None = None,
) -> IncidentState:
    """
    Create a fresh IncidentState for a new incident run.

    Args:
        alert_payload: Raw alert JSON from CloudWatch, PagerDuty, or manual input
        alert_source:  "cloudwatch" | "pagerduty" | "manual"
        alert_id:      Optional external alert ID

    Returns:
        IncidentState with all fields initialised
    """
    return IncidentState(
        # Input
        alert_id=alert_id or str(uuid.uuid4()),
        alert_source=alert_source,
        alert_payload=alert_payload,
        # Triage output (set by Triage agent)
        severity=None,
        affected_services=[],
        triage_reasoning="",
        # Research output (set by Researcher agent)
        runbooks_found=[],
        web_results=[],
        # Synthesis output (set by Synthesiser — Day 2)
        incident_summary="",
        proposed_actions=[],
        draft_slack_msg="",
        # Human review (set by human via UI — Day 2)
        human_decision=None,
        human_feedback=None,
        # Action output (set by Action agent — Day 3)
        slack_posted=False,
        # Metadata
        run_id=str(uuid.uuid4()),
        retry_count=0,
    )


# ── CLI visualisation ─────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--visualise", action="store_true")
    args = parser.parse_args()

    graph = build_graph()

    if args.visualise:
        try:
            png_data = graph.get_graph().draw_mermaid_png()
            with open("graph.png", "wb") as f:
                f.write(png_data)
            print("Graph saved to graph.png")
        except Exception:
            print("Mermaid diagram:")
            print(graph.get_graph().draw_mermaid())
    else:
        print("Graph compiled successfully")
        print(
            "Nodes:",
            list(graph.nodes.keys()) if hasattr(graph, "nodes") else "compiled",
        )
