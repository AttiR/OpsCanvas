"""Retry approve after Slack/action failure (not feedback-loop escalation)."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api.incidents import verify_token
from main import app


@pytest.fixture
def client():
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "sub-1",
        "email": "a@b.com",
    }
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestActionRetryReview:
    def test_retry_approve_after_action_escalation(self, client):
        run_id = "retry-slack-1"
        state = {
            "run_id": run_id,
            "severity": "P2",
            "affected_services": ["api"],
            "incident_summary": "summary",
            "proposed_actions": ["fix"],
            "draft_slack_msg": "draft",
            "human_decision": "approved",
            "retry_count": 0,
            "slack_posted": False,
            "_status": "escalated",
            "outcome": "escalated",
            "_error": "pipeline_failed: slack timeout",
        }

        with (
            patch("app.api.incidents.load_state", return_value=state),
            patch("app.api.incidents.save_state") as mock_save,
            patch("app.api.incidents.dispatch_background") as mock_dispatch,
            patch("app.api.incidents.record_action_audit"),
        ):
            resp = client.post(
                f"/api/incidents/{run_id}/review",
                json={"decision": "approved"},
                headers={"Authorization": "Bearer test"},
            )

        assert resp.status_code == 200
        mock_dispatch.assert_called_once_with("run_action", run_id)
        saved = mock_save.call_args[0][1]
        assert saved["_status"] == "running"
        assert saved.get("outcome") is None

    def test_cannot_retry_after_feedback_loop_escalation(self, client):
        run_id = "retry-slack-2"
        state = {
            "run_id": run_id,
            "incident_summary": "x",
            "human_decision": None,
            "retry_count": 3,
            "slack_posted": False,
            "_status": "escalated",
            "outcome": "escalated",
            "_pipeline_phase": "escalate",
            "_error": "max_feedback_loops_exceeded",
        }

        with patch("app.api.incidents.load_state", return_value=state):
            resp = client.post(
                f"/api/incidents/{run_id}/review",
                json={"decision": "approved"},
                headers={"Authorization": "Bearer test"},
            )

        assert resp.status_code == 409
        assert "feedback retries" in resp.json()["detail"]
