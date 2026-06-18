"""
OpsCanvas — Graph Runner
==========================
Executes pipeline steps outside the HTTP request lifecycle.

Layer 5: LangGraph RedisSaver checkpoints every transition. A graph paused
before the action node survives Lambda cold starts; resume reloads the
checkpoint and continues from the exact node.
"""

import logging
from typing import Any

from langgraph.types import Command

from app.core.approval_ttl import expire_pending_approval, is_approval_expired
from app.core.cost_meter import CostBreakerError
from app.core.dead_letter import dead_letter_incident
from app.guardrails.triage_abstain import is_auto_close_eligible
from app.core.graph_checkpointer import graph_checkpointer, graph_thread_config
from app.core.langfuse_tracing import (
    finalize_root_span,
    flush_langfuse,
    incident_root_span,
)
from app.core.redis_store import load_state, save_state
from app.graph.builder import build_graph, run_human_review

logger = logging.getLogger(__name__)


def _mark_run_failed(
    run_id: str,
    exc: Exception,
    root: Any,
    *,
    cost_breaker: bool = False,
    dead_letter: bool = True,
) -> None:
    try:
        current = load_state(run_id) or {}
        current["_status"] = "failed"
        current["_error"] = str(exc)
        if cost_breaker:
            current["_cost_breaker"] = True
        if dead_letter:
            current = dead_letter_incident(
                run_id,
                current,
                reason=f"pipeline_failed: {exc}",
            )
        save_state(run_id, current)
        finalize_root_span(root, current)
    except Exception:
        pass


def _merge_checkpoint_to_redis(run_id: str, graph, config: dict) -> dict:
    """Sync LangGraph checkpoint values into opscanvas:run:{run_id} for API polling."""
    snap = graph.get_state(config)
    base = load_state(run_id) or {}
    if snap and snap.values:
        merged = {**base, **dict(snap.values)}
    else:
        merged = base
    save_state(run_id, merged)
    return merged


def _paused_before_action(graph, config: dict) -> bool:
    snap = graph.get_state(config)
    return bool(snap.next) and "action" in snap.next


def _mark_awaiting_review(run_id: str, graph, config: dict) -> dict:
    merged = _merge_checkpoint_to_redis(run_id, graph, config)
    merged["_status"] = "awaiting_review"
    merged["_pipeline_phase"] = "human_review"
    save_state(run_id, merged)
    return merged


def _invoke_graph(graph, config: dict, initial_state: dict | None) -> Any:
    """Start or resume a checkpointed graph run."""
    snap = graph.get_state(config)
    if snap and snap.values:
        return graph.invoke(None, config)
    if initial_state is None:
        raise ValueError("No checkpoint and no initial state for graph invoke")
    return graph.invoke(dict(initial_state), config)


def execute_graph(run_id: str) -> None:
    """Run triage → researcher → synthesiser → human_review → pause before action."""
    state = load_state(run_id)
    if state is None:
        logger.error("Graph execution aborted — no state run_id=%s", run_id)
        return

    if is_approval_expired(state):
        save_state(run_id, expire_pending_approval(run_id, state))
        return

    with incident_root_span(run_id, "run_incident") as root:
        try:
            with graph_checkpointer() as checkpointer:
                graph = build_graph(checkpointer)
                config = graph_thread_config(run_id)

                _invoke_graph(graph, config, state)

                if _paused_before_action(graph, config):
                    final = _mark_awaiting_review(run_id, graph, config)
                    finalize_root_span(root, final)
                    logger.info("Graph paused before action — run_id=%s", run_id)
                    return

                final = _merge_checkpoint_to_redis(run_id, graph, config)
                if final.get("_status") not in ("awaiting_review", "failed", "expired"):
                    final["_status"] = "completed"
                    save_state(run_id, final)
                if is_auto_close_eligible(final) and not final.get(
                    "_auto_close_audited"
                ):
                    from app.audit.action_log import record_action_audit

                    record_action_audit(final, "auto_close", approver="system")
                    final["_auto_close_audited"] = True
                    save_state(run_id, final)
                finalize_root_span(root, final)
                logger.info("Graph run complete — run_id=%s", run_id)
        except CostBreakerError as exc:
            logger.error("Cost breaker — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root, cost_breaker=True)
        except Exception as exc:
            logger.error("Graph failed — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root)
    flush_langfuse()


def execute_synthesiser_retry(run_id: str) -> None:
    """
    Re-run synthesiser → human_review after rejection.

    Checkpoint stays paused before action; state is synced so a fresh Lambda
    can resume approval from the same interrupt.
    """
    with incident_root_span(run_id, "run_synthesiser_retry") as root:
        try:
            from app.agents.synthesiser import run_synthesiser

            current = load_state(run_id)
            if current is None:
                logger.error("Synthesiser retry aborted — no state run_id=%s", run_id)
                return

            if current.get("_status") in ("completed", "expired"):
                logger.info(
                    "Retry skipped — status=%s run_id=%s",
                    current.get("_status"),
                    run_id,
                )
                finalize_root_span(root, current)
                return
            if current.get("human_decision") == "approved":
                logger.info("Retry skipped — already approved run_id=%s", run_id)
                finalize_root_span(root, current)
                return

            current["_pipeline_phase"] = "synthesiser"
            current["_status"] = "running"
            save_state(run_id, current)

            current.update(run_synthesiser(current))
            save_state(run_id, current)

            if current.get("outcome") == "escalated":
                current = dead_letter_incident(
                    run_id,
                    current,
                    reason="max_feedback_loops_exceeded",
                )
                save_state(run_id, current)
                finalize_root_span(root, current)
                logger.warning("Synthesiser retry escalated — run_id=%s", run_id)
                return

            run_human_review(current)
            saved = load_state(run_id) or current

            with graph_checkpointer() as checkpointer:
                graph = build_graph(checkpointer)
                config = graph_thread_config(run_id)
                graph.update_state(config, saved)
                _mark_awaiting_review(run_id, graph, config)

            finalize_root_span(root, saved)
            logger.info("Synthesiser retry complete — run_id=%s", run_id)
        except CostBreakerError as exc:
            logger.error("Cost breaker on retry — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root, cost_breaker=True)
        except Exception as exc:
            logger.error("Synthesiser retry failed — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root)
    flush_langfuse()


def execute_action(run_id: str, *, approver: str | None = None) -> None:
    """
    Resume a checkpointed graph after human approval.

    Runs the action node on a new Lambda/process; Slack delivery is idempotent.
    """
    with incident_root_span(run_id, "run_action") as root:
        try:
            current = load_state(run_id)
            if current is None:
                logger.error("Action aborted — no state run_id=%s", run_id)
                return

            if is_approval_expired(current):
                save_state(run_id, expire_pending_approval(run_id, current))
                finalize_root_span(root, current)
                return

            if current.get("human_decision") != "approved":
                logger.warning("Action skipped — not approved run_id=%s", run_id)
                finalize_root_span(root, current)
                return

            if current.get("_status") == "completed" and current.get("slack_posted"):
                logger.info("Action skipped — already completed run_id=%s", run_id)
                finalize_root_span(root, current)
                return

            current["_pipeline_phase"] = "action"
            current["_status"] = "running"
            save_state(run_id, current)

            with graph_checkpointer() as checkpointer:
                graph = build_graph(checkpointer)
                config = graph_thread_config(run_id)

                graph.update_state(
                    config,
                    {
                        "human_decision": "approved",
                        "human_feedback": current.get("human_feedback"),
                        "_pipeline_phase": "action",
                        "_status": "running",
                    },
                )

                graph.invoke(
                    Command(
                        resume={
                            "approval": current.get("approver_sub")
                            or approver
                            or "engineer"
                        }
                    ),
                    config,
                )

                final = _merge_checkpoint_to_redis(run_id, graph, config)
                final["_status"] = "completed"
                final["_pipeline_phase"] = "action"
                save_state(run_id, final)

            finalize_root_span(root, final)
            logger.info("Action complete — run_id=%s", run_id)
        except CostBreakerError as exc:
            logger.error("Cost breaker on action — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root, cost_breaker=True)
        except Exception as exc:
            logger.error("Action failed — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root)
    flush_langfuse()


def execute_escalate(run_id: str) -> None:
    """Dead-letter an incident that exhausted human feedback loops."""
    with incident_root_span(run_id, "run_escalate") as root:
        try:
            current = load_state(run_id)
            if current is None:
                logger.error("Escalate aborted — no state run_id=%s", run_id)
                return

            final = dead_letter_incident(
                run_id,
                current,
                reason="max_feedback_loops_exceeded",
            )
            save_state(run_id, final)
            finalize_root_span(root, final)
            logger.warning("Incident escalated to DLQ — run_id=%s", run_id)
        except Exception as exc:
            logger.error("Escalate failed — run_id=%s: %s", run_id, exc)
            _mark_run_failed(run_id, exc, root, dead_letter=False)
    flush_langfuse()


TASK_HANDLERS = {
    "run_graph": execute_graph,
    "run_synthesiser_retry": execute_synthesiser_retry,
    "run_action": execute_action,
    "run_escalate": execute_escalate,
}


def handle_task(task: str, run_id: str) -> None:
    """Dispatch an internal pipeline task by name."""
    handler = TASK_HANDLERS.get(task)
    if handler is None:
        logger.error("Unknown pipeline task=%s run_id=%s", task, run_id)
        return
    handler(run_id)
