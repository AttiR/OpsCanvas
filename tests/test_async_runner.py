"""Tests for async task dispatch and graph runner task routing."""

import json
from unittest.mock import MagicMock, patch

import pytest


class TestAsyncRunner:
    def test_dispatch_uses_thread_locally(self):
        from app.core import async_runner

        with patch.dict("os.environ", {}, clear=True):
            with patch("threading.Thread") as mock_thread:
                mock_thread.return_value.start = MagicMock()
                async_runner.dispatch_background("run_graph", "run-123")

        mock_thread.assert_called_once()
        assert mock_thread.return_value.start.called

    def test_dispatch_uses_lambda_when_on_aws(self):
        import sys
        from app.core import async_runner

        mock_client = MagicMock()
        mock_boto3 = MagicMock()
        mock_boto3.client.return_value = mock_client
        with patch.dict(
            "os.environ",
            {"AWS_LAMBDA_FUNCTION_NAME": "opscanvas-api-prod"},
        ):
            with patch.dict(sys.modules, {"boto3": mock_boto3}):
                async_runner.dispatch_background("run_graph", "run-456")

        mock_client.invoke.assert_called_once_with(
            FunctionName="opscanvas-api-prod",
            InvocationType="Event",
            Payload=json.dumps({"opscanvas_task": "run_graph", "run_id": "run-456"}),
        )

    def test_unknown_task_raises(self):
        from app.core.async_runner import dispatch_background

        with pytest.raises(ValueError, match="Unknown pipeline task"):
            dispatch_background("not_a_task", "run-789")


class TestGraphRunner:
    def test_handle_task_routes_run_graph(self):
        from app.core import graph_runner

        mock_exec = MagicMock()
        with patch.dict(graph_runner.TASK_HANDLERS, {"run_graph": mock_exec}):
            graph_runner.handle_task("run_graph", "abc")
        mock_exec.assert_called_once_with("abc")

    def test_handle_task_ignores_unknown_task(self):
        from app.core.graph_runner import handle_task

        with patch("app.core.graph_runner.execute_graph") as mock_exec:
            handle_task("bogus", "abc")
        mock_exec.assert_not_called()
