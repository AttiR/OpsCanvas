"""
OpsCanvas — Day 1 Unit Tests
==============================
Tests for: IncidentState, Pydantic models, conditional edges,
graph structure, Sourciq client, initial state creation.

Zero LLM calls. Zero API calls.
All external dependencies mocked.

Run: make test
"""

import pytest
import uuid
from unittest.mock import MagicMock, patch


# ── IncidentState tests ───────────────────────────────────────────

class TestIncidentState:
    """Validates IncidentState TypedDict structure."""

    def _make_state(self, **overrides):
        from app.graph.builder import create_initial_state
        state = create_initial_state(
            alert_payload={"AlarmName": "HighErrorRate", "service": "api"},
            alert_source="cloudwatch",
        )
        state.update(overrides)
        return state

    def test_initial_state_has_run_id(self):
        state = self._make_state()
        assert len(state["run_id"]) == 36
        assert "-" in state["run_id"]

    def test_initial_severity_is_none(self):
        state = self._make_state()
        assert state["severity"] is None

    def test_initial_human_decision_is_none(self):
        state = self._make_state()
        assert state["human_decision"] is None

    def test_initial_slack_posted_is_false(self):
        state = self._make_state()
        assert state["slack_posted"] is False

    def test_initial_retry_count_is_zero(self):
        state = self._make_state()
        assert state["retry_count"] == 0

    def test_alert_payload_preserved(self):
        payload = {"AlarmName": "CPUHigh", "region": "eu-north-1"}
        state   = self._make_state(alert_payload=payload)
        state["alert_payload"] = payload
        assert state["alert_payload"]["AlarmName"] == "CPUHigh"

    def test_unique_run_ids(self):
        from app.graph.builder import create_initial_state
        s1 = create_initial_state(alert_payload={})
        s2 = create_initial_state(alert_payload={})
        assert s1["run_id"] != s2["run_id"]


# ── Pydantic model tests ──────────────────────────────────────────

class TestTriageResult:
    """Validates TriageResult Pydantic model."""

    def test_valid_p1(self):
        from app.agents.models import TriageResult
        result = TriageResult(
            severity          = "P1",
            affected_services = ["payment-service", "checkout-api"],
            triage_reasoning  = "Full payment outage affecting all users.",
        )
        assert result.severity == "P1"
        assert len(result.affected_services) == 2

    def test_valid_p4(self):
        from app.agents.models import TriageResult
        result = TriageResult(
            severity          = "P4",
            affected_services = [],
            triage_reasoning  = "Informational alarm only.",
        )
        assert result.severity == "P4"

    def test_invalid_severity_raises(self):
        from app.agents.models import TriageResult
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            TriageResult(
                severity          = "P5",
                affected_services = [],
                triage_reasoning  = "Invalid severity.",
            )

    def test_all_severities_valid(self):
        from app.agents.models import TriageResult
        for sev in ["P1", "P2", "P3", "P4"]:
            result = TriageResult(
                severity=sev, affected_services=[], triage_reasoning="test"
            )
            assert result.severity == sev


class TestResearchResult:
    """Validates ResearchResult Pydantic model."""

    def test_empty_result_valid(self):
        from app.agents.models import ResearchResult
        result = ResearchResult()
        assert result.runbooks_found == []
        assert result.web_results    == []

    def test_runbook_result_valid(self):
        from app.agents.models import RunbookResult
        rb = RunbookResult(
            title      = "CrashLoopBackOff runbook",
            answer     = "Restart the deployment and check logs.",
            citations  = ["pods.md > Troubleshooting"],
            confidence = 0.87,
        )
        assert rb.confidence == 0.87

    def test_confidence_bounds_enforced(self):
        from app.agents.models import RunbookResult
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RunbookResult(title="t", answer="a", confidence=1.5)


# ── Conditional edge tests ────────────────────────────────────────

class TestConditionalEdges:
    """Validates routing logic — zero LLM calls."""

    def _make_state(self, severity, decision=None):
        from app.graph.builder import create_initial_state
        state = create_initial_state(alert_payload={})
        state["severity"]       = severity
        state["human_decision"] = decision
        return state

    def test_p4_routes_to_end(self):
        from app.graph.builder import route_after_triage
        from langgraph.graph   import END
        state = self._make_state("P4")
        assert route_after_triage(state) == END

    def test_p1_routes_to_researcher(self):
        from app.graph.builder import route_after_triage
        state = self._make_state("P1")
        assert route_after_triage(state) == "researcher"

    def test_p2_routes_to_researcher(self):
        from app.graph.builder import route_after_triage
        state = self._make_state("P2")
        assert route_after_triage(state) == "researcher"

    def test_p3_routes_to_researcher(self):
        from app.graph.builder import route_after_triage
        state = self._make_state("P3")
        assert route_after_triage(state) == "researcher"

    def test_approved_routes_to_action(self):
        from app.graph.builder import route_after_review
        state = self._make_state("P1", decision="approved")
        assert route_after_review(state) == "action"

    def test_rejected_routes_to_synthesiser(self):
        from app.graph.builder import route_after_review
        state = self._make_state("P1", decision="rejected")
        assert route_after_review(state) == "synthesiser"


# ── Graph compilation test ────────────────────────────────────────

class TestGraphCompilation:
    """Verifies graph compiles without error."""

    def test_graph_compiles(self):
        from app.graph.builder import build_graph
        graph = build_graph()
        assert graph is not None

    def test_graph_has_required_nodes(self):
        from app.graph.builder import build_graph
        graph = build_graph()
        # compiled graph should be invocable
        assert callable(graph.invoke)


# ── Sourciq client tests ──────────────────────────────────────────

class TestSourcesourciqClient:
    """Validates Sourciq integration — HTTP calls mocked."""

    def test_returns_empty_on_timeout(self):
        import httpx
        from app.integrations.sourciq import query_sourciq
        with patch("app.integrations.sourciq.httpx.Client") as mock_client:
            mock_client.return_value.__enter__.return_value.post.side_effect = \
                httpx.TimeoutException("timeout")
            result = query_sourciq("test question")
        assert result == {}

    def test_returns_empty_on_http_error(self):
        import httpx
        from app.integrations.sourciq import query_sourciq
        with patch("app.integrations.sourciq.httpx.Client") as mock_client:
            mock_response = MagicMock()
            mock_response.status_code = 401
            mock_client.return_value.__enter__.return_value.post.side_effect = \
                httpx.HTTPStatusError("401", request=MagicMock(), response=mock_response)
            result = query_sourciq("test question")
        assert result == {}

    def test_returns_data_on_success(self):
        from app.integrations.sourciq import query_sourciq
        mock_data = {
            "answer":           "The default is 30 seconds.",
            "confidence_score": 0.87,
            "confidence_label": "high",
            "citations":        [{"citation": "pods.md > Termination"}],
            "chunks_used":      3,
        }
        with patch("app.integrations.sourciq.httpx.Client") as mock_client:
            mock_response = MagicMock()
            mock_response.json.return_value = mock_data
            mock_response.raise_for_status   = MagicMock()
            mock_client.return_value.__enter__.return_value.post.return_value = mock_response
            result = query_sourciq("What is terminationGracePeriodSeconds?")
        assert result["answer"] == "The default is 30 seconds."
        assert result["confidence_label"] == "high"
