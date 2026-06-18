"""
① Triage accuracy — labelled alerts vs expected severity.

Requires ANTHROPIC_API_KEY. Run via: make eval
Threshold: ≥ 0.85
"""

import pytest

from app.agents.triage import run_triage
from app.evals.fixtures import load_alert, load_triage_labels
from app.evals.harness import run_to_pause
from app.evals.report import TRIAGE_ACCURACY_THRESHOLD, check_threshold
from app.evals.routing import assert_p4_auto_closed
from app.evals.triage_metrics import triage_report
from app.graph.builder import create_initial_state


@pytest.mark.eval
def test_triage_accuracy(anthropic_api_key):
    labels = load_triage_labels()
    predictions: list[str] = []
    expected: list[str] = []
    ids: list[str] = []

    for row in labels:
        state = create_initial_state(
            alert_payload=row["alert_payload"],
            alert_source=row["alert_source"],
        )
        result = run_triage(state)
        predictions.append(result["severity"])
        expected.append(row["expected_severity"])
        ids.append(row["id"])

    report = triage_report(predictions, expected, ids)
    check = check_threshold(
        report["accuracy"],
        TRIAGE_ACCURACY_THRESHOLD,
        "triage_accuracy",
    )

    assert check["passed"], (
        f"Triage accuracy {report['accuracy']:.2%} below {TRIAGE_ACCURACY_THRESHOLD:.0%}. "
        f"Cases: {report['cases']}"
    )


@pytest.mark.eval
def test_live_triage_p4_triggers_auto_close(anthropic_api_key):
    """Live triage on P4 alert → routing must auto-close (no human review)."""
    alert = load_alert("low_disk_p4.json")
    state = create_initial_state(alert_payload=alert, alert_source="cloudwatch")
    triage_result = run_triage(state)

    if triage_result["severity"] != "P4":
        pytest.skip(
            f"Model classified low_disk as {triage_result['severity']}, not P4"
        )

    final = run_to_pause(alert, mock_triage=triage_result)
    assert_p4_auto_closed(final)
