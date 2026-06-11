"""
OpsCanvas — Graph Runner
==========================
Executes pipeline steps outside the HTTP request lifecycle.

On Lambda, each task runs in its own invocation (async self-invoke) so work
is not lost when API Gateway returns 202. Locally, the same handlers run in
a background thread.
"""

import logging

from app.core.redis_store import load_state, save_state
from app.graph.builder import build_graph

logger = logging.getLogger(__name__)


def execute_graph(run_id: str) -> None:
    """Run triage → researcher → synthesiser → human_review."""
    state = load_state(run_id)
    if state is None:
        logger.error("Graph execution aborted — no state run_id=%s", run_id)
        return

    try:
        graph = build_graph()
        graph.invoke(dict(state))

        saved = load_state(run_id)
        if saved and saved.get("human_decision") == "approved":
            logger.info("Graph done — already approved run_id=%s", run_id)
            return
        if saved and saved.get("_status") in ("awaiting_review", "completed"):
            logger.info("Graph paused at human review — run_id=%s", run_id)
            return

        final = dict(saved or state)
        final["_status"] = "completed"
        save_state(run_id, final)
        logger.info("Graph run complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Graph failed — run_id=%s: %s", run_id, exc)
        try:
            current = load_state(run_id) or {}
            current["_status"] = "failed"
            current["_error"] = str(exc)
            save_state(run_id, current)
        except Exception:
            pass


def execute_synthesiser_retry(run_id: str) -> None:
    """Re-run synthesiser → human_review after engineer rejection."""
    try:
        from app.agents.synthesiser import run_synthesiser
        from app.graph.builder import run_human_review

        current = load_state(run_id)
        if current is None:
            logger.error("Synthesiser retry aborted — no state run_id=%s", run_id)
            return

        if current.get("_status") == "completed":
            logger.info("Retry skipped — already completed run_id=%s", run_id)
            return
        if current.get("human_decision") == "approved":
            logger.info("Retry skipped — already approved run_id=%s", run_id)
            return

        current["_pipeline_phase"] = "synthesiser"
        save_state(run_id, current)

        current.update(run_synthesiser(current))
        save_state(run_id, current)
        run_human_review(current)
        logger.info("Synthesiser retry complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Synthesiser retry failed — run_id=%s: %s", run_id, exc)
        try:
            current = load_state(run_id) or {}
            current["_status"] = "failed"
            current["_error"] = str(exc)
            save_state(run_id, current)
        except Exception:
            pass


def execute_action(run_id: str) -> None:
    """Run action agent directly after approval."""
    try:
        from app.agents.action import run_action

        current = load_state(run_id)
        if current is None:
            logger.error("Action aborted — no state run_id=%s", run_id)
            return
        if current.get("human_decision") != "approved":
            logger.warning("Action skipped — not approved run_id=%s", run_id)
            return

        current["_pipeline_phase"] = "action"
        save_state(run_id, current)

        result = run_action(current)
        current.update(result)
        current["_status"] = "completed"
        save_state(run_id, current)
        logger.info("Action complete — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Action failed — run_id=%s: %s", run_id, exc)
        try:
            current = load_state(run_id) or {}
            current["_status"] = "failed"
            current["_error"] = str(exc)
            save_state(run_id, current)
        except Exception:
            pass


TASK_HANDLERS = {
    "run_graph": execute_graph,
    "run_synthesiser_retry": execute_synthesiser_retry,
    "run_action": execute_action,
}


def handle_task(task: str, run_id: str) -> None:
    """Dispatch an internal pipeline task by name."""
    handler = TASK_HANDLERS.get(task)
    if handler is None:
        logger.error("Unknown pipeline task=%s run_id=%s", task, run_id)
        return
    handler(run_id)
