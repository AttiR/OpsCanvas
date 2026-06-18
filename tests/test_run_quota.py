"""
OpsCanvas — Day 5 Unit Tests
==============================
Tests for: run quota enforcement, atomic increment, 429 response,
quota endpoint, remaining runs calculation.

Zero Redis calls — all mocked.

Run: make test
"""

import pytest
from unittest.mock import MagicMock, patch


class TestRunQuota:
    """Validates run quota logic — Redis mocked."""

    def _mock_redis(self, incr_return=1, get_return=None):
        mock = MagicMock()
        mock.incr.return_value = incr_return
        mock.get.return_value  = str(get_return) if get_return is not None else None
        return mock

    def test_first_run_allowed(self):
        from app.core.run_quota import check_and_increment
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.return_value = self._mock_redis(incr_return=1)
            result = check_and_increment("sub-123", "user@test.com")
        assert result == 1

    def test_second_run_allowed(self):
        from app.core.run_quota import check_and_increment
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.return_value = self._mock_redis(incr_return=2)
            result = check_and_increment("sub-123", "user@test.com")
        assert result == 2

    def test_third_run_allowed(self):
        from app.core.run_quota import check_and_increment
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.return_value = self._mock_redis(incr_return=3)
            result = check_and_increment("sub-123", "user@test.com")
        assert result == 3

    def test_fifth_run_allowed(self):
        from app.core.run_quota import check_and_increment, MAX_RUNS
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.return_value = self._mock_redis(incr_return=MAX_RUNS)
            result = check_and_increment("sub-123", "user@test.com")
        assert result == MAX_RUNS

    def test_sixth_run_raises_429(self):
        from app.core.run_quota import check_and_increment, MAX_RUNS
        from fastapi import HTTPException
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_client = self._mock_redis(incr_return=MAX_RUNS + 1)
            mock_get.return_value = mock_client
            with pytest.raises(HTTPException) as exc_info:
                check_and_increment("sub-123", "user@test.com")
        assert exc_info.value.status_code == 429
        assert exc_info.value.detail["error"] == "quota_exceeded"
        # Verify decr was called to undo the increment
        mock_client.decr.assert_called_once()

    def test_quota_exceeded_message_is_clear(self):
        from app.core.run_quota import check_and_increment, MAX_RUNS
        from fastapi import HTTPException
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.return_value = self._mock_redis(incr_return=MAX_RUNS + 1)
            with pytest.raises(HTTPException) as exc_info:
                check_and_increment("sub-123", "user@test.com")
        detail = exc_info.value.detail
        assert "quota_exceeded"    in detail["error"]
        assert str(MAX_RUNS)       in detail["message"]
        assert MAX_RUNS            == detail["runs_limit"]

    def test_get_run_count_returns_zero_on_miss(self):
        from app.core.run_quota import get_run_count
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_client = MagicMock()
            mock_client.get.return_value = None
            mock_get.return_value = mock_client
            result = get_run_count("sub-new")
        assert result == 0

    def test_get_run_count_returns_current_value(self):
        from app.core.run_quota import get_run_count
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_client = MagicMock()
            mock_client.get.return_value = "2"
            mock_get.return_value = mock_client
            result = get_run_count("sub-123")
        assert result == 2

    def test_get_remaining_returns_max_minus_used(self):
        from app.core.run_quota import get_remaining, MAX_RUNS
        with patch("app.core.run_quota.get_run_count", return_value=1):
            result = get_remaining("sub-123")
        assert result == MAX_RUNS - 1

    def test_get_remaining_never_negative(self):
        from app.core.run_quota import get_remaining, MAX_RUNS
        with patch("app.core.run_quota.get_run_count", return_value=MAX_RUNS + 5):
            result = get_remaining("sub-123")
        assert result == 0

    def test_redis_failure_allows_run(self):
        """Redis failure should not block users — allow the run."""
        from app.core.run_quota import check_and_increment
        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.side_effect = Exception("Redis connection refused")
            result = check_and_increment("sub-123", "user@test.com")
        assert result == 1

    def test_quota_override_raises_limit_for_matching_email(self, monkeypatch):
        monkeypatch.setenv("QUOTA_OVERRIDE_EMAIL", "owner@example.com:20")
        from app.core.run_quota import MAX_RUNS, get_run_limit, check_and_increment

        assert get_run_limit("owner@example.com") == 20
        assert get_run_limit("other@example.com") == MAX_RUNS

        with patch("app.core.run_quota._get_client") as mock_get:
            mock_get.return_value = self._mock_redis(incr_return=6)
            result = check_and_increment("sub-owner", "owner@example.com")
        assert result == 6

    def test_max_runs_reads_account_run_limit_env(self):
        import os
        from app.core.run_quota import MAX_RUNS

        expected = int(os.environ.get("ACCOUNT_RUN_LIMIT", "5"))
        assert MAX_RUNS == expected


class TestQuotaAPIContracts:
    """Validates quota-related API models."""

    def test_submit_response_has_quota_fields(self):
        from app.api.incidents import SubmitAlertResponse
        from app.core.run_quota import MAX_RUNS
        resp = SubmitAlertResponse(
            run_id         = "test-123",
            runs_used      = 1,
            runs_remaining = MAX_RUNS - 1,
            message        = f"Run started. {MAX_RUNS - 1} runs remaining.",
        )
        assert resp.runs_used      == 1
        assert resp.runs_remaining == MAX_RUNS - 1
        assert resp.runs_limit     == MAX_RUNS

    def test_quota_response_model(self):
        from app.api.incidents import QuotaResponse
        from app.core.run_quota import MAX_RUNS
        resp = QuotaResponse(
            runs_used      = 2,
            runs_remaining = MAX_RUNS - 2,
            email          = "user@test.com",
        )
        assert resp.runs_limit == MAX_RUNS
