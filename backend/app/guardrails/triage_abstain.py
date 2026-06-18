"""⑤ Low-confidence abstain after triage — never auto-close on weak signal."""

from __future__ import annotations

import os
from typing import Any


def triage_confidence_threshold() -> float:
    raw = os.environ.get("TRIAGE_CONFIDENCE_THRESHOLD", "0.6")
    try:
        return float(raw)
    except ValueError:
        return 0.6


def get_triage_confidence(state: dict[str, Any]) -> float:
    value = state.get("triage_confidence")
    if value is None:
        return 1.0
    return float(value)


def should_abstain_after_triage(state: dict[str, Any]) -> bool:
    """True → route to human pipeline; never P4 auto-close."""
    if state.get("injection_detected"):
        return True
    return get_triage_confidence(state) < triage_confidence_threshold()


def is_auto_close_eligible(state: dict[str, Any]) -> bool:
    return state.get("severity") == "P4" and not should_abstain_after_triage(state)
