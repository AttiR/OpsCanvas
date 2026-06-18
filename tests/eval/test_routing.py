"""
② Routing correctness — must score 1.0.

Uses mocked triage/research/synthesis so routing is pure graph logic.
Zero LLM calls. Runs in make test.
"""

import pytest

from app.evals.fixtures import load_alert, load_golden_incidents
from app.evals.harness import outcome_matches, run_full, run_to_pause
from app.evals.report import ROUTING_SCORE_THRESHOLD
from app.evals.routing import (
    assert_escalated_to_review,
    assert_p4_auto_closed,
    routing_score,
)


class TestRoutingCorrectness:
    def test_p4_auto_closes(self):
        alert = load_alert("low_disk_p4.json")
        state = run_to_pause(
            alert,
            mock_triage={
                "severity": "P4",
                "affected_services": ["log-aggregator"],
                "triage_reasoning": "Internal disk alert — no customer impact.",
            },
        )
        assert_p4_auto_closed(state)

    def test_p1_escalates_to_human_review(self):
        alert = load_alert("core_down_p1.json")
        state = run_to_pause(
            alert,
            mock_triage={
                "severity": "P1",
                "affected_services": ["core-api"],
                "triage_reasoning": "Full outage on core API.",
            },
            mock_research={"runbooks_found": [], "web_results": []},
            mock_synthesis={
                "incident_summary": "Core API has 0 healthy hosts.",
                "proposed_actions": ["Check ALB targets"],
                "draft_slack_msg": "🔴 P1 | core-api | Outage",
            },
        )
        assert_escalated_to_review(state, "P1")

    def test_p2_escalates_to_human_review(self):
        alert = load_alert("high_error_p2.json")
        state = run_to_pause(
            alert,
            mock_triage={
                "severity": "P2",
                "affected_services": ["payment-service"],
                "triage_reasoning": "Elevated 5xx on payments.",
            },
            mock_research={"runbooks_found": [], "web_results": []},
            mock_synthesis={
                "incident_summary": "HTTP5xxRate at 8.2% on payment-service.",
                "proposed_actions": ["Check payment logs"],
                "draft_slack_msg": "🟠 P2 | payment-service | High 5xx",
            },
        )
        assert_escalated_to_review(state, "P2")

    def test_routing_suite_scores_perfect(self):
        """All routing cases must pass — threshold = 1.0."""
        cases = [
            (
                load_alert("low_disk_p4.json"),
                {
                    "severity": "P4",
                    "affected_services": ["log-aggregator"],
                    "triage_reasoning": "P4",
                },
                "auto_closed",
            ),
            (
                load_alert("core_down_p1.json"),
                {
                    "severity": "P1",
                    "affected_services": ["core-api"],
                    "triage_reasoning": "P1",
                },
                "awaiting_review",
            ),
            (
                load_alert("high_error_p2.json"),
                {
                    "severity": "P2",
                    "affected_services": ["payment-service"],
                    "triage_reasoning": "P2",
                },
                "awaiting_review",
            ),
        ]

        results = []
        for alert, triage, expected_outcome in cases:
            kwargs = {"mock_triage": triage}
            if triage["severity"] != "P4":
                kwargs["mock_research"] = {"runbooks_found": [], "web_results": []}
                kwargs["mock_synthesis"] = {
                    "incident_summary": "Eval summary.",
                    "proposed_actions": ["Act"],
                    "draft_slack_msg": "P | svc | msg",
                }
            state = run_to_pause(alert, **kwargs)
            results.append(outcome_matches(state, expected_outcome))

        score = routing_score(results)
        assert score == ROUTING_SCORE_THRESHOLD


class TestE2ERoutingGolden:
    """④ Golden incidents with mocked agents — trajectory outcome checks."""

    @pytest.mark.parametrize("case", load_golden_incidents(), ids=lambda c: c["id"])
    def test_golden_incident_outcome(self, case):
        final = run_full(case)
        assert outcome_matches(final, case["expected_outcome"])
        assert final.get("severity") == case["expected_severity"]
        if case.get("approve"):
            assert final.get("slack_posted") is True
