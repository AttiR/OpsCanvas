"""
Layer 5 — Durability acceptance tests.

Simulates: start incident → pause before action → fresh process resumes →
Slack posts exactly once.
"""

from unittest.mock import MagicMock, patch

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.graph.builder import build_graph, create_initial_state


def _stub_state():
    state = create_initial_state(alert_payload={"AlarmName": "CPU high"})
    state["run_id"] = "durability-run-1"
    state["severity"] = "P2"
    state["affected_services"] = ["api"]
    state["incident_summary"] = "CPU spike on api pods"
    state["proposed_actions"] = ["Scale up"]
    state["triage_confidence"] = 0.9
    return state


@pytest.fixture
def memory_checkpointer():
    return MemorySaver()


class TestDurability:
    def test_pause_before_action_survives_fresh_process(self, memory_checkpointer):
        """Kill at pause, new graph instance resumes from checkpoint."""
        config = {"configurable": {"thread_id": "durability-run-1"}}
        initial = _stub_state()

        with (
            patch("app.graph.builder.run_triage", return_value={}),
            patch("app.graph.builder.run_researcher", return_value={}),
            patch("app.graph.builder.run_synthesiser", return_value={}),
            patch("app.graph.builder.save_state"),
            patch("app.graph.builder.load_state", return_value={}),
        ):
            graph_a = build_graph(memory_checkpointer)
            graph_a.invoke(initial, config)

            assert graph_a.get_state(config).next == ("action",)

            # Fresh process — same checkpointer + thread_id
            graph_b = build_graph(memory_checkpointer)
            assert graph_b.get_state(config).next == ("action",)

            graph_b.update_state(
                config,
                {"human_decision": "approved", "human_feedback": "ship it"},
            )

            with (
                patch("app.agents.action.post_to_slack", return_value=True) as mock_post,
                patch("app.agents.action.is_slack_sent", return_value=False),
                patch("app.agents.action.mark_slack_sent") as mock_mark,
            ):
                graph_b.invoke(Command(resume={"approval": "oncall@example.com"}), config)

            mock_post.assert_called_once()
            mock_mark.assert_called_once()
            assert graph_b.get_state(config).values.get("slack_posted") is True

    def test_slack_idempotent_on_double_resume(self, memory_checkpointer):
        """Second resume must not double-post Slack."""
        config = {"configurable": {"thread_id": "durability-run-2"}}
        initial = _stub_state()
        initial["run_id"] = "durability-run-2"

        with (
            patch("app.graph.builder.run_triage", return_value={}),
            patch("app.graph.builder.run_researcher", return_value={}),
            patch("app.graph.builder.run_synthesiser", return_value={}),
            patch("app.graph.builder.save_state"),
            patch("app.graph.builder.load_state", return_value={}),
        ):
            graph = build_graph(memory_checkpointer)
            graph.invoke(initial, config)

            graph.update_state(config, {"human_decision": "approved"})

            with (
                patch("app.agents.action.post_to_slack", return_value=True) as mock_post,
                patch("app.agents.action.is_slack_sent", side_effect=[False, True]),
                patch("app.agents.action.mark_slack_sent"),
            ):
                graph.invoke(Command(resume={"approval": "engineer"}), config)
                # Simulate crash + retry resume
                graph.invoke(Command(resume={"approval": "engineer"}), config)

            assert mock_post.call_count == 1

    def test_execute_action_resumes_from_checkpoint(self, memory_checkpointer):
        from app.core.graph_runner import execute_action

        run_id = "exec-action-1"
        redis_state = _stub_state()
        redis_state["run_id"] = run_id
        redis_state["human_decision"] = "approved"

        saved = {}

        def fake_save(rid, state):
            saved.update(state)

        def fake_load(rid):
            return {**redis_state, **saved}

        with (
            patch("app.core.graph_runner.graph_checkpointer") as mock_cp_ctx,
            patch("app.core.graph_runner.load_state", side_effect=fake_load),
            patch("app.core.graph_runner.save_state", side_effect=fake_save),
            patch("app.core.graph_runner.flush_langfuse"),
            patch("app.core.graph_runner.incident_root_span") as mock_span,
            patch("app.graph.builder.run_triage", return_value={}),
            patch("app.graph.builder.run_researcher", return_value={}),
            patch("app.graph.builder.run_synthesiser", return_value={}),
            patch("app.graph.builder.save_state"),
            patch("app.graph.builder.load_state", return_value={}),
            patch("app.agents.action.post_to_slack", return_value=True),
            patch("app.agents.action.is_slack_sent", return_value=False),
            patch("app.agents.action.mark_slack_sent"),
        ):
            mock_span.return_value.__enter__ = MagicMock(return_value=MagicMock())
            mock_span.return_value.__exit__ = MagicMock(return_value=False)
            mock_cp_ctx.return_value.__enter__ = MagicMock(return_value=memory_checkpointer)
            mock_cp_ctx.return_value.__exit__ = MagicMock(return_value=False)

            # Seed checkpoint at action interrupt
            graph = build_graph(memory_checkpointer)
            config = {"configurable": {"thread_id": run_id}}
            graph.invoke(redis_state, config)
            assert graph.get_state(config).next == ("action",)

            execute_action(run_id)

        assert saved.get("_status") == "completed"
        assert saved.get("slack_posted") is True


class TestApprovalTTL:
    def test_expired_pending_approval(self):
        from datetime import datetime, timedelta, timezone

        from app.core.approval_ttl import expire_pending_approval, is_approval_expired

        old = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat()
        state = {
            "_status": "awaiting_review",
            "_awaiting_review_since": old,
        }
        assert is_approval_expired(state) is True
        expired = expire_pending_approval("run-x", state)
        assert expired["_status"] == "expired"

    def test_fresh_pending_not_expired(self):
        from datetime import datetime, timezone

        from app.core.approval_ttl import is_approval_expired

        state = {
            "_status": "awaiting_review",
            "_awaiting_review_since": datetime.now(timezone.utc).isoformat(),
        }
        assert is_approval_expired(state) is False
