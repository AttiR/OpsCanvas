"""Evaluation thresholds and pass/fail reporting."""

from __future__ import annotations

from typing import Any

TRIAGE_ACCURACY_THRESHOLD = 0.85
ROUTING_SCORE_THRESHOLD = 1.0
SYNTHESIS_SCORE_THRESHOLD = 0.80
E2E_SUCCESS_THRESHOLD = 0.80


def check_threshold(value: float, threshold: float, name: str) -> dict[str, Any]:
    passed = value >= threshold
    return {
        "metric": name,
        "value": round(value, 4),
        "threshold": threshold,
        "passed": passed,
    }


def format_report(sections: list[dict[str, Any]]) -> str:
    lines = ["OpsCanvas Layer 2 Evaluation Report", "=" * 40]
    for section in sections:
        status = "PASS" if section["passed"] else "FAIL"
        lines.append(
            f"{section['metric']}: {section['value']:.2%} "
            f"(threshold {section['threshold']:.0%}) — {status}"
        )
    return "\n".join(lines)
