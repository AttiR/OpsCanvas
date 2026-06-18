"""Layer 6 — reliability tests."""

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.core.reliability import (
    graph_recursion_limit,
    invoke_config,
    is_transient_http_status,
    max_feedback_loops,
    node_timeout_seconds,
)


class TestReliabilityConfig:
    def test_defaults(self):
        assert max_feedback_loops() == 3
        assert graph_recursion_limit() == 25
        assert node_timeout_seconds() == 30.0

    def test_invoke_config_includes_recursion_limit(self):
        cfg = invoke_config("run-abc")
        assert cfg["configurable"]["thread_id"] == "run-abc"
        assert cfg["recursion_limit"] == graph_recursion_limit()

    def test_transient_http_status(self):
        assert is_transient_http_status(429) is True
        assert is_transient_http_status(503) is True
        assert is_transient_http_status(404) is False


class TestCallLlmFallback:
    def test_falls_back_to_secondary_model(self):
        import anthropic

        from app.core.reliability import call_llm, fallback_model, primary_model

        primary_resp = MagicMock()
        primary_resp.content = [MagicMock(text='{"ok": true}')]
        primary_resp.usage = MagicMock(input_tokens=1, output_tokens=1)

        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with patch("app.core.reliability.anthropic.Anthropic") as mock_cls:
                with patch("app.core.reliability._messages_create") as mock_create:
                    with patch("app.core.reliability.record_llm"):
                        mock_create.side_effect = [
                            anthropic.InternalServerError(
                                message="overloaded",
                                response=MagicMock(status_code=503),
                                body=None,
                            ),
                            primary_resp,
                        ]
                        resp = call_llm(
                            run_id="r1",
                            node="triage",
                            system="sys",
                            messages=[{"role": "user", "content": "hi"}],
                            max_tokens=10,
                        )

        assert resp is primary_resp
        assert mock_create.call_args_list[0].kwargs["model"] == primary_model()
        assert mock_create.call_args_list[1].kwargs["model"] == fallback_model()


class TestTavilyDegrade:
    def test_researcher_sets_degraded_when_tavily_fails(self):
        from app.graph.builder import create_initial_state
        from app.agents.researcher import run_researcher

        state = create_initial_state(alert_payload={"AlarmName": "CPU"})
        state["severity"] = "P2"
        state["affected_services"] = ["api"]
        state["triage_confidence"] = 0.9

        with (
            patch("app.agents.researcher.query_sourciq", return_value={}),
            patch("app.agents.researcher.TavilyClient") as mock_tavily,
            patch("app.agents.researcher.call_llm") as mock_llm,
        ):
            mock_tavily.return_value.search.side_effect = RuntimeError("tavily down")
            mock_llm.return_value.content = [
                MagicMock(text='{"research_notes": "alert only"}')
            ]
            mock_llm.return_value.usage = MagicMock(input_tokens=1, output_tokens=1)
            result = run_researcher(state)

        assert result["degraded"] is True
        assert result["web_results"] == []
        assert result["triage_confidence"] == 0.5


class TestDeadLetter:
    def test_dead_letter_pushes_and_alerts(self):
        from app.core.dead_letter import dead_letter_incident

        state = {"run_id": "dlq-1", "severity": "P1", "_status": "running"}
        with (
            patch("app.core.dead_letter.push_to_dlq") as mock_push,
            patch("app.core.dead_letter.notify_operator") as mock_notify,
        ):
            updated = dead_letter_incident("dlq-1", state, "test_reason")

        mock_push.assert_called_once()
        mock_notify.assert_called_once()
        assert updated["_status"] == "escalated"
        assert updated["outcome"] == "escalated"


class TestSlackRetries:
    def test_slack_retries_transient_503(self):
        from app.agents.action import _post_slack_request

        ok = MagicMock()
        ok.raise_for_status = MagicMock()

        with patch("app.agents.action.httpx.Client") as mock_client:
            inst = mock_client.return_value.__enter__.return_value
            inst.post.side_effect = [
                httpx.HTTPStatusError(
                    "err",
                    request=MagicMock(),
                    response=MagicMock(status_code=503),
                ),
                ok,
            ]
            _post_slack_request("https://hooks.slack.com/x", {"text": "hi"})

        assert inst.post.call_count == 2
