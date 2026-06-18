"""Evaluation harness — run graph trajectories with in-memory Redis + checkpoints."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from typing import Any, Iterator
from unittest.mock import patch

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.core.graph_checkpointer import graph_thread_config
from app.core.langfuse_tracing import derive_outcome
from app.graph.builder import build_graph, create_initial_state


def _mock_from_dict(fn_path: str, payload: dict[str, Any]):
    """Return a patch context that makes a node return a fixed dict."""

    def _node(_state: dict[str, Any]) -> dict[str, Any]:
        return dict(payload)

    return patch(fn_path, _node)


@contextmanager
def memory_redis() -> Iterator[dict[str, dict[str, Any]]]:
    """In-memory Redis for eval runs — no Upstash required."""
    store: dict[str, dict[str, Any]] = {}

    def save_state(run_id: str, state: dict[str, Any]) -> None:
        store[run_id] = dict(state)

    def load_state(run_id: str) -> dict[str, Any] | None:
        return store.get(run_id)

    targets = [
        "app.graph.builder.save_state",
        "app.graph.builder.load_state",
        "app.core.redis_store.save_state",
        "app.core.redis_store.load_state",
        "app.core.graph_runner.load_state",
        "app.core.graph_runner.save_state",
    ]
    with ExitStack() as stack:
        for target in targets:
            if target.endswith("save_state"):
                stack.enter_context(patch(target, save_state))
            else:
                stack.enter_context(patch(target, load_state))
        yield store


def _finalize_store_from_graph(
    store: dict[str, dict[str, Any]],
    run_id: str,
    graph,
    config: dict,
    fallback: dict[str, Any],
) -> dict[str, Any]:
    snap = graph.get_state(config)
    merged = {**fallback, **dict(snap.values or {})}
    if snap.next and "action" in snap.next:
        merged["_status"] = "awaiting_review"
        merged["_pipeline_phase"] = "human_review"
    elif merged.get("_status") not in ("awaiting_review", "failed"):
        merged["_status"] = "completed"
    store[run_id] = merged
    return merged


def run_to_pause(
    alert_payload: dict[str, Any],
    *,
    alert_source: str = "cloudwatch",
    mock_triage: dict[str, Any] | None = None,
    mock_research: dict[str, Any] | None = None,
    mock_synthesis: dict[str, Any] | None = None,
    checkpointer: MemorySaver | None = None,
) -> dict[str, Any]:
    """
    Run the graph until P4 auto-close or interrupt-before-action pause.

    Pass mock_* dicts to fix agent outputs (routing eval uses mock_triage only).
    """
    cp = checkpointer or MemorySaver()

    with memory_redis() as store:
        state = create_initial_state(
            alert_payload=alert_payload,
            alert_source=alert_source,  # type: ignore[arg-type]
        )
        run_id = state["run_id"]
        initial = dict(state)
        initial["_status"] = "running"
        initial["_pipeline_phase"] = "triage"
        store[run_id] = initial

        with ExitStack() as stack:
            if mock_triage is not None:
                stack.enter_context(
                    _mock_from_dict("app.graph.builder.run_triage", mock_triage)
                )
            if mock_research is not None:
                stack.enter_context(
                    _mock_from_dict("app.graph.builder.run_researcher", mock_research)
                )
            if mock_synthesis is not None:
                stack.enter_context(
                    _mock_from_dict("app.graph.builder.run_synthesiser", mock_synthesis)
                )

            graph = build_graph(cp)
            config = graph_thread_config(run_id)
            graph.invoke(dict(state), config)
            final = _finalize_store_from_graph(store, run_id, graph, config, initial)

        return final


def run_full(
    case: dict[str, Any],
    *,
    mock_slack: bool = True,
) -> dict[str, Any]:
    """
    Run a golden incident through pause → optional approve → action.

    Uses mocked agent outputs from the golden case unless running live eval.
    """
    cp = MemorySaver()
    state = run_to_pause(
        case["alert_payload"],
        alert_source=case.get("alert_source", "cloudwatch"),
        mock_triage=case.get("mock_triage"),
        mock_research=case.get("mock_research"),
        mock_synthesis=case.get("mock_synthesis"),
        checkpointer=cp,
    )

    if not case.get("approve"):
        return state

    if state.get("_status") != "awaiting_review":
        return state

    run_id = state["run_id"]

    with memory_redis() as store:
        approved = dict(state)
        approved["human_decision"] = "approved"
        approved["_status"] = "running"
        approved["_pipeline_phase"] = "action"
        store[run_id] = approved

        with ExitStack() as stack:
            if mock_slack:
                stack.enter_context(
                    patch("app.agents.action.post_to_slack", return_value=True)
                )
                stack.enter_context(
                    patch("app.agents.action.is_slack_sent", return_value=False)
                )
                stack.enter_context(patch("app.agents.action.mark_slack_sent"))

            graph = build_graph(cp)
            config = graph_thread_config(run_id)
            graph.update_state(
                config,
                {
                    "human_decision": "approved",
                    "_status": "running",
                    "_pipeline_phase": "action",
                },
            )
            graph.invoke(Command(resume={"approval": "eval"}), config)
            final = _finalize_store_from_graph(store, run_id, graph, config, approved)
            final["_status"] = "completed"
            final["slack_posted"] = True
            store[run_id] = final

        return dict(store.get(run_id, approved))


def outcome_matches(state: dict[str, Any], expected: str) -> bool:
    return derive_outcome(state) == expected
