"""② Routing correctness — deterministic graph branching."""

from __future__ import annotations

from typing import Any

from app.core.langfuse_tracing import derive_outcome


def assert_p4_auto_closed(state: dict[str, Any]) -> None:
    assert state.get("severity") == "P4", f"expected P4, got {state.get('severity')}"
    assert derive_outcome(state) == "auto_closed"
    assert state.get("_status") == "completed"
    assert state.get("human_decision") is None
    assert state.get("incident_summary", "") == ""


def assert_escalated_to_review(state: dict[str, Any], severity: str) -> None:
    assert state.get("severity") == severity, (
        f"expected {severity}, got {state.get('severity')}"
    )
    assert state.get("_status") == "awaiting_review"
    assert derive_outcome(state) == "awaiting_review"
    assert state.get("human_decision") is None
    assert state.get("incident_summary", "") != ""


def routing_score(results: list[bool]) -> float:
    if not results:
        return 0.0
    return sum(results) / len(results)
