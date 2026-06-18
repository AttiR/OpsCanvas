"""
④ End-to-end golden incidents — full trajectory outcome.

Mocked-agent golden runs: make test (free).
Live LLM golden runs: make eval (costs $).
"""

import pytest

from app.agents.triage import run_triage
from app.evals.fixtures import load_triage_labels
from app.evals.harness import outcome_matches, run_full
from app.evals.report import E2E_SUCCESS_THRESHOLD, check_threshold
from app.evals.fixtures import load_golden_incidents
from app.graph.builder import create_initial_state


class TestE2EGoldenMocked:
    """Golden incidents with mocked agents — always runs in make test."""

    def test_e2e_success_rate_mocked(self):
        cases = load_golden_incidents()
        results = [outcome_matches(run_full(c), c["expected_outcome"]) for c in cases]
        rate = sum(results) / len(results)
        check = check_threshold(rate, E2E_SUCCESS_THRESHOLD, "e2e_success_mocked")
        assert check["passed"], (
            f"E2E success {rate:.2%} below {E2E_SUCCESS_THRESHOLD:.0%}"
        )


@pytest.mark.eval
def test_e2e_live_triage_golden(anthropic_api_key):
    """Live triage on golden labels — severity must match expected."""
    labels = load_triage_labels()
    hits = 0
    for row in labels:
        state = create_initial_state(
            alert_payload=row["alert_payload"],
            alert_source=row["alert_source"],
        )
        result = run_triage(state)
        if result["severity"] == row["expected_severity"]:
            hits += 1

    rate = hits / len(labels)
    check = check_threshold(rate, E2E_SUCCESS_THRESHOLD, "e2e_live_triage")
    assert check["passed"]
