"""Layer 7 — security & audit tests."""

import json
from unittest.mock import MagicMock, patch

import pytest

from app.audit.redact import contains_secret_material, redact


class TestRedact:
    def test_strips_anthropic_key(self):
        raw = "key is sk-ant-api03-abcdefghijklmnopqrstuvwxyz"
        assert "[REDACTED]" in redact(raw)
        assert "sk-ant" not in redact(raw)

    def test_strips_slack_webhook(self):
        url = "https://hooks.slack.com/services/T00/B00/xxxyyyzzz"
        assert "[REDACTED]" in redact(url)

    def test_redacts_sensitive_dict_keys(self):
        out = redact({"api_key": "secret123", "severity": "P2"})
        assert out["api_key"] == "[REDACTED]"
        assert out["severity"] == "P2"

    def test_contains_secret_material(self):
        assert contains_secret_material("sk-ant-api03-abc1234567890") is True
        assert contains_secret_material("normal alert text") is False


class TestActionAuditLog:
    def test_record_appends_to_redis(self):
        from app.audit.action_log import record_action_audit

        store: dict[str, list[str]] = {}

        def fake_rpush(key, value):
            store.setdefault(key, []).append(value)

        mock_client = MagicMock()
        mock_client.rpush.side_effect = fake_rpush
        mock_client.expire = MagicMock()

        state = {
            "run_id": "inc-1",
            "severity": "P2",
            "approver_sub": "google-sub-123",
            "incident_summary": "API errors elevated",
            "proposed_actions": ["Check logs"],
            "affected_services": ["api"],
        }

        with (
            patch("app.audit.action_log._get_client", return_value=mock_client),
            patch("app.audit.action_log.annotate_audit_metadata"),
        ):
            entry = record_action_audit(state, "slack_post")

        assert entry["incident_id"] == "inc-1"
        assert entry["approver"] == "google-sub-123"
        assert entry["action"] == "slack_post"
        assert "ts" in entry

        saved = json.loads(store["opscanvas:audit:inc-1"][0])
        assert saved["approver"] == "google-sub-123"

    def test_auto_close_uses_system_approver(self):
        from app.audit.action_log import record_action_audit

        mock_client = MagicMock()
        with (
            patch("app.audit.action_log._get_client", return_value=mock_client),
            patch("app.audit.action_log.annotate_audit_metadata"),
        ):
            entry = record_action_audit(
                {"run_id": "p4-1", "severity": "P4", "triage_reasoning": "noise"},
                "auto_close",
            )

        assert entry["approver"] == "system"
        assert entry["action"] == "auto_close"

    def test_list_audit_entries(self):
        from app.audit.action_log import list_audit_entries

        entries = [
            json.dumps({"action": "auto_close", "approver": "system"}),
            json.dumps({"action": "slack_post", "approver": "sub-1"}),
        ]
        mock_client = MagicMock()
        mock_client.lrange.return_value = entries

        with patch("app.audit.action_log._get_client", return_value=mock_client):
            result = list_audit_entries("inc-99")

        assert len(result) == 2
        assert result[0]["action"] == "auto_close"


class TestReviewRecordsApprover:
    def test_approve_stores_approver_sub(self):
        from app.api.incidents import review_incident, ReviewRequest

        state = {
            "run_id": "r1",
            "_status": "awaiting_review",
            "incident_summary": "summary",
            "retry_count": 0,
            "affected_services": [],
            "proposed_actions": [],
            "draft_slack_msg": "",
            "slack_posted": False,
            "_cost_usd": 0,
            "_cost_breakdown": {},
        }

        with (
            patch("app.api.incidents.load_state", return_value=state),
            patch("app.api.incidents.save_state") as mock_save,
            patch("app.api.incidents.dispatch_background"),
            patch("app.api.incidents.record_action_audit") as mock_audit,
            patch("app.api.incidents.is_approval_expired", return_value=False),
        ):
            review_incident(
                "r1",
                ReviewRequest(decision="approved"),
                user_info={"sub": "google-abc", "email": "oncall@example.com"},
            )

        saved = mock_save.call_args[0][1]
        assert saved["approver_sub"] == "google-abc"
        mock_audit.assert_called_once()
        assert mock_audit.call_args[0][1] == "review_approved"
