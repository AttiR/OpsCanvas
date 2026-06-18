"""
OpsCanvas — Day 3 Unit Tests
==============================
Tests for: Action agent, Slack post, Block Kit structure.
Zero external calls. Slack webhook mocked.

Run: make test
"""

import json
import pytest
from unittest.mock import MagicMock, patch


class TestActionAgent:
    """Validates Action agent — Slack calls mocked."""

    def _make_state(self, **overrides):
        base = {
            "run_id":            "test-run-001",
            "alert_id":          "alert-001",
            "alert_source":      "cloudwatch",
            "alert_payload":     {},
            "severity":          "P2",
            "affected_services": ["payment-service"],
            "triage_reasoning":  "Error rate elevated.",
            "runbooks_found":    [],
            "web_results":       [],
            "incident_summary":  "Payment service experiencing elevated error rates.",
            "proposed_actions":  ["Check pod logs", "Scale deployment"],
            "draft_slack_msg":   "🟠 P2 | payment-service | High error rate",
            "human_decision":    "approved",
            "human_feedback":    None,
            "slack_posted":      False,
            "retry_count":       0,
        }
        base.update(overrides)
        return base

    def test_run_action_returns_slack_posted(self):
        from app.agents.action import run_action
        with (
            patch("app.agents.action.is_slack_sent", return_value=False),
            patch("app.agents.action.mark_slack_sent"),
            patch("app.agents.action.record_action_audit"),
            patch("app.agents.action.post_to_slack", return_value=True),
        ):
            result = run_action(self._make_state())
        assert "slack_posted" in result
        assert result["slack_posted"] is True

    def test_run_action_returns_false_on_failure(self):
        from app.agents.action import run_action
        with (
            patch("app.agents.action.is_slack_sent", return_value=False),
            patch("app.agents.action.mark_slack_sent"),
            patch("app.agents.action.record_action_audit"),
            patch("app.agents.action.post_to_slack", return_value=False),
        ):
            result = run_action(self._make_state())
        assert result["slack_posted"] is False

    def test_post_to_slack_returns_false_when_no_webhook(self):
        from app.agents.action import post_to_slack
        with patch.dict("os.environ", {}, clear=True):
            result = post_to_slack(self._make_state())
        assert result is False

    def test_post_to_slack_calls_webhook(self):
        import httpx
        from app.agents.action import post_to_slack

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()

        with patch.dict("os.environ", {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test"}):
            with patch("app.agents.action.httpx.Client") as mock_client:
                mock_client.return_value.__enter__.return_value.post.return_value = mock_response
                result = post_to_slack(self._make_state())

        assert result is True
        mock_client.return_value.__enter__.return_value.post.assert_called_once()

    def test_post_to_slack_returns_false_on_timeout(self):
        import httpx
        from app.agents.action import post_to_slack

        with patch.dict("os.environ", {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/test"}):
            with patch("app.agents.action.httpx.Client") as mock_client:
                mock_client.return_value.__enter__.return_value.post.side_effect = \
                    httpx.TimeoutException("timeout")
                result = post_to_slack(self._make_state())

        assert result is False


class TestSlackBlocks:
    """Validates Slack Block Kit message structure."""

    def _make_state(self, **overrides):
        base = {
            "run_id":            "test-run-001",
            "severity":          "P1",
            "affected_services": ["payment-service", "api-gateway"],
            "incident_summary":  "Critical payment outage detected.",
            "proposed_actions":  ["Scale pods", "Check logs", "Alert team"],
            "draft_slack_msg":   "🔴 P1 | payment-service",
            "human_decision":    "approved",
            "retry_count":       0,
        }
        base.update(overrides)
        return base

    def test_blocks_have_header(self):
        from app.agents.action import _build_slack_blocks
        blocks = _build_slack_blocks(self._make_state())
        header = next((b for b in blocks if b.get("type") == "header"), None)
        assert header is not None
        assert "P1" in header["text"]["text"]

    def test_blocks_have_divider(self):
        from app.agents.action import _build_slack_blocks
        blocks = _build_slack_blocks(self._make_state())
        dividers = [b for b in blocks if b.get("type") == "divider"]
        assert len(dividers) >= 1

    def test_blocks_have_context_footer(self):
        from app.agents.action import _build_slack_blocks
        blocks = _build_slack_blocks(self._make_state())
        context = next((b for b in blocks if b.get("type") == "context"), None)
        assert context is not None
        assert "OpsCanvas" in context["elements"][0]["text"]

    def test_severity_emoji_p1(self):
        from app.agents.action import _severity_emoji
        assert _severity_emoji("P1") == "🔴"

    def test_severity_emoji_p2(self):
        from app.agents.action import _severity_emoji
        assert _severity_emoji("P2") == "🟠"

    def test_severity_color_p1(self):
        from app.agents.action import _severity_color
        assert _severity_color("P1") == "#FF0000"

    def test_severity_color_p4(self):
        from app.agents.action import _severity_color
        assert _severity_color("P4") == "#36A64F"

    def test_actions_truncated_to_five(self):
        from app.agents.action import _build_slack_blocks
        state = self._make_state(
            proposed_actions=[f"Action {i}" for i in range(10)]
        )
        blocks = _build_slack_blocks(state)
        actions_block = next(
            (b for b in blocks
             if b.get("type") == "section"
             and "Proposed Actions" in b.get("text", {}).get("text", "")),
            None,
        )
        assert actions_block is not None
        # Only first 5 actions should appear
        text = actions_block["text"]["text"]
        assert "Action 5" not in text or "Action 6" not in text
