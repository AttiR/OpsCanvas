"""
Layer 1 — Langfuse observability for the incident pipeline.

One incident (run_id) maps to one trace tree across Lambda invocations:
  - execute_graph        → triage → researcher → synthesiser → human_review
  - execute_action       → action (after human approval)
  - execute_synthesiser_retry → synthesiser → human_review (reject path)

Deterministic trace_id from run_id stitches start and resume into one trace.
session_id=run_id groups the trace in Langfuse Sessions.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_langfuse = None


def is_enabled() -> bool:
    return bool(
        os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")
    )


def get_langfuse():
    global _langfuse
    if not is_enabled():
        return None
    if _langfuse is None:
        from langfuse import Langfuse

        _langfuse = Langfuse(
            public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
            secret_key=os.environ["LANGFUSE_SECRET_KEY"],
            host=os.environ.get("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"),
        )
    return _langfuse


def flush_langfuse() -> None:
    client = get_langfuse()
    if client is not None:
        client.flush()


def incident_trace_id(run_id: str) -> str | None:
    client = get_langfuse()
    if client is None:
        return None
    return client.create_trace_id(seed=run_id)


def derive_outcome(state: dict[str, Any]) -> str:
    if state.get("_status") == "failed":
        return "failed"
    if state.get("severity") == "P4":
        return "auto_closed"
    if state.get("_status") == "awaiting_review":
        return "awaiting_review"
    if state.get("slack_posted"):
        return "completed"
    if state.get("_status") == "completed":
        return "completed"
    return "running"


def build_tags(state: dict[str, Any]) -> list[str]:
    tags = ["opscanvas"]
    severity = state.get("severity")
    if severity:
        tags.append(severity)
    tags.append(derive_outcome(state))
    return tags


def finalize_root_span(root: Any, state: dict[str, Any]) -> None:
    if root is None:
        return
    tags = build_tags(state)
    if state.get("_cost_breaker"):
        tags.append("cost_breaker")
    cost_meta = {
        "total_cost_usd": state.get("_cost_usd", 0.0),
        "node_costs": state.get("_cost_breakdown") or {},
    }
    root.update(
        output={
            "severity": state.get("severity"),
            "status": state.get("_status"),
            "outcome": derive_outcome(state),
            "total_cost_usd": cost_meta["total_cost_usd"],
        },
        metadata={"tags": tags, "node": "incident_root", **cost_meta},
    )


@contextmanager
def incident_root_span(run_id: str, name: str) -> Iterator[Any]:
    """Open a root span for one pipeline task (one Lambda invocation)."""
    client = get_langfuse()
    if client is None:
        yield None
        return

    from langfuse import propagate_attributes

    trace_id = client.create_trace_id(seed=run_id)
    with client.start_as_current_observation(
        as_type="span",
        name=name,
        trace_context={"trace_id": trace_id},
        input={"run_id": run_id},
    ) as root:
        with propagate_attributes(session_id=run_id, tags=["opscanvas"]):
            yield root


def annotate_node(node: str, **fields: Any) -> None:
    """Attach node metadata to the active @observe span."""
    if not is_enabled():
        return
    try:
        from langfuse import get_client

        get_client().update_current_span(metadata={"node": node, **fields})
    except Exception as exc:
        logger.debug("Langfuse node annotation skipped: %s", exc)


def annotate_audit_metadata(**fields: Any) -> None:
    """Attach approver / audit action to the active Langfuse trace."""
    if not is_enabled():
        return
    try:
        from langfuse import get_client

        get_client().update_current_trace(metadata=fields)
    except Exception as exc:
        logger.debug("Langfuse audit metadata skipped: %s", exc)
