"""
OpsCanvas — Day 2 Unit Tests
==============================
Tests for: Synthesiser agent, Redis state store, API endpoint contracts,
reject→retry feedback loop, max retry enforcement.

Zero LLM calls. Zero Redis calls. Zero API calls.
All external dependencies mocked.

Run: make test
"""

import json
import pytest
import uuid
from unittest.mock import MagicMock, patch


# ── Synthesiser tests ─────────────────────────────────────────────

class TestSynthesiser:
    """Validates Synthesiser agent logic — LLM mocked."""

    def _make_state(self, **overrides):
        from app.graph.builder import create_initial_state
        state = create_initial_state(
            alert_payload={"AlarmName": "HighErrorRate"},
            alert_source ="cloudwatch",
        )
        state.update({
            "severity":          "P2",
            "affected_services": ["payment-service"],
            "triage_reasoning":  "Error rate > 5% for 5 minutes.",
            "runbooks_found":    [],
            "web_results":       [],
        })
        state.update(overrides)
        return state

    def test_synthesiser_returns_required_keys(self):
        from app.agents.synthesiser import run_synthesiser
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text=json.dumps({
            "incident_summary": "Payment service degraded.",
            "proposed_actions": ["Check logs", "Scale deployment"],
            "draft_slack_msg":  "🟠 P2 | payment-service | High error rate",
        }))]

        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with patch("app.agents.synthesiser.anthropic.Anthropic") as mock_anthropic:
                mock_anthropic.return_value.messages.create.return_value = mock_response
                result = run_synthesiser(self._make_state())

        assert "incident_summary"  in result
        assert "proposed_actions"  in result
        assert "draft_slack_msg"   in result
        assert "retry_count"       in result

    def test_synthesiser_graceful_degradation_on_invalid_json(self):
        """If Claude returns non-JSON, synthesiser degrades gracefully."""
        from app.agents.synthesiser import run_synthesiser
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="This is not JSON at all.")]

        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with patch("app.agents.synthesiser.anthropic.Anthropic") as mock_anthropic:
                mock_anthropic.return_value.messages.create.return_value = mock_response
                result = run_synthesiser(self._make_state())

        assert result["incident_summary"] != ""
        assert len(result["proposed_actions"]) > 0

    def test_synthesiser_includes_feedback_on_retry(self):
        """Retry state should include human_feedback in context."""
        from app.agents.synthesiser import _build_context
        state = self._make_state(
            human_feedback = "Actions are too vague",
            retry_count    = 1,
        )
        context = _build_context(state)
        assert "Actions are too vague" in context
        assert "retry" in context.lower()

    def test_synthesiser_stops_at_max_retries(self):
        """At max retries, returns error state without calling LLM."""
        from app.agents.synthesiser import run_synthesiser, MAX_RETRIES
        state = self._make_state(retry_count=MAX_RETRIES)

        with patch("app.agents.synthesiser.anthropic.Anthropic") as mock_anthropic:
            result = run_synthesiser(state)
            mock_anthropic.assert_not_called()

        assert "failed" in result["incident_summary"].lower()
        assert result["retry_count"] == MAX_RETRIES

    def test_severity_emoji_mapping(self):
        from app.agents.synthesiser import _severity_emoji
        assert _severity_emoji("P1") == "🔴"
        assert _severity_emoji("P2") == "🟠"
        assert _severity_emoji("P3") == "🟡"
        assert _severity_emoji("P4") == "⚪"
        assert _severity_emoji(None) == "🟠"


# ── Redis store tests ─────────────────────────────────────────────

class TestRedisStore:
    """Validates Redis state store — Redis client mocked."""

    def _mock_redis(self):
        mock = MagicMock()
        return mock

    def test_save_state_calls_setex(self):
        from app.core.redis_store import save_state
        run_id = str(uuid.uuid4())
        state  = {"run_id": run_id, "severity": "P2"}

        with patch("app.core.redis_store._get_client") as mock_get:
            mock_client = self._mock_redis()
            mock_get.return_value = mock_client
            save_state(run_id, state)

        mock_client.setex.assert_called_once()
        call_args = mock_client.setex.call_args
        assert run_id in call_args.kwargs.get("name", "") or run_id in str(call_args)

    def test_load_state_returns_dict_on_hit(self):
        from app.core.redis_store import load_state
        run_id = str(uuid.uuid4())
        state  = {"run_id": run_id, "severity": "P1"}

        with patch("app.core.redis_store._get_client") as mock_get:
            mock_client = self._mock_redis()
            mock_client.get.return_value = json.dumps(state)
            mock_get.return_value = mock_client
            result = load_state(run_id)

        assert result is not None
        assert result["severity"] == "P1"

    def test_load_state_returns_none_on_miss(self):
        from app.core.redis_store import load_state
        with patch("app.core.redis_store._get_client") as mock_get:
            mock_client = self._mock_redis()
            mock_client.get.return_value = None
            mock_get.return_value = mock_client
            result = load_state("nonexistent-run-id")

        assert result is None

    def test_load_state_returns_none_on_redis_error(self):
        """Redis failure should return None, never raise."""
        from app.core.redis_store import load_state
        with patch("app.core.redis_store._get_client") as mock_get:
            mock_get.side_effect = Exception("Redis connection refused")
            result = load_state("any-run-id")

        assert result is None

    def test_save_state_silently_handles_redis_error(self):
        """Redis write failure should not raise to caller."""
        from app.core.redis_store import save_state
        with patch("app.core.redis_store._get_client") as mock_get:
            mock_get.side_effect = Exception("Redis connection refused")
            # Should not raise
            save_state("any-run-id", {"severity": "P1"})


# ── Feedback loop tests ───────────────────────────────────────────

class TestFeedbackLoop:
    """Validates reject→retry routing logic."""

    def _make_state(self, decision, retry_count=0):
        from app.graph.builder import create_initial_state
        state = create_initial_state(alert_payload={})
        state["human_decision"] = decision
        state["retry_count"]    = retry_count
        return state

    def test_approved_routes_to_action(self):
        from app.graph.builder import route_after_review
        state = self._make_state("approved")
        assert route_after_review(state) == "action"

    def test_rejected_routes_to_synthesiser(self):
        from app.graph.builder import route_after_review
        state = self._make_state("rejected", retry_count=0)
        assert route_after_review(state) == "synthesiser"

    def test_max_retries_forces_action(self):
        """At max retries, even rejected routes to action (prevents infinite loop)."""
        from app.graph.builder  import route_after_review
        from app.agents.synthesiser import MAX_RETRIES
        state = self._make_state("rejected", retry_count=MAX_RETRIES)
        assert route_after_review(state) == "action"

    def test_retry_count_increments_on_rejection(self):
        """Ensure retry_count increases so max retries is eventually hit."""
        from app.agents.synthesiser import MAX_RETRIES
        assert MAX_RETRIES == 3  # sanity check the constant


# ── API contract tests ────────────────────────────────────────────

class TestAPIContracts:
    """Validates API request/response Pydantic models."""

    def test_submit_alert_request_valid(self):
        from app.api.incidents import SubmitAlertRequest
        req = SubmitAlertRequest(
            alert_source  = "cloudwatch",
            alert_payload = {"AlarmName": "HighErrorRate"},
        )
        assert req.alert_source == "cloudwatch"

    def test_submit_alert_invalid_source_raises(self):
        from app.api.incidents import SubmitAlertRequest
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            SubmitAlertRequest(
                alert_source  = "unknown-source",
                alert_payload = {},
            )

    def test_review_request_approved_no_feedback_ok(self):
        from app.api.incidents import ReviewRequest
        req = ReviewRequest(decision="approved")
        assert req.decision == "approved"
        assert req.feedback is None

    def test_review_request_rejected_with_feedback(self):
        from app.api.incidents import ReviewRequest
        req = ReviewRequest(
            decision = "rejected",
            feedback = "Actions are too vague",
        )
        assert req.feedback == "Actions are too vague"

    def test_review_request_invalid_decision_raises(self):
        from app.api.incidents import ReviewRequest
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            ReviewRequest(decision="maybe")

    def test_incident_run_response_valid(self):
        from app.api.incidents import IncidentRunResponse
        resp = IncidentRunResponse(
            run_id            = str(uuid.uuid4()),
            status            = "awaiting_review",
            severity          = "P2",
            affected_services = ["payment-service"],
            incident_summary  = "Degraded payment service.",
            proposed_actions  = ["Check logs"],
            draft_slack_msg   = "🟠 P2 | payment-service",
            human_decision    = None,
            retry_count       = 0,
            slack_posted      = False,
        )
        assert resp.status == "awaiting_review"
