"""
OpsCanvas — Async Task Dispatcher
====================================
Routes pipeline work to a dedicated Lambda invocation in production,
or a background thread when running locally with uvicorn.
"""

import json
import logging
import os
import threading

from app.core.graph_runner import TASK_HANDLERS

logger = logging.getLogger(__name__)


def dispatch_background(task: str, run_id: str) -> None:
    """
    Start pipeline work without blocking the HTTP response.

    Lambda: async self-invoke (InvocationType=Event) gets a full timeout budget.
    Local: daemon thread — uvicorn keeps the process alive.
    """
    if task not in TASK_HANDLERS:
        raise ValueError(f"Unknown pipeline task: {task}")

    fn_name = os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    if fn_name:
        import boto3

        payload = json.dumps({"opscanvas_task": task, "run_id": run_id})
        boto3.client("lambda").invoke(
            FunctionName=fn_name,
            InvocationType="Event",
            Payload=payload,
        )
        logger.info("Dispatched %s via Lambda — run_id=%s", task, run_id)
        return

    handler = TASK_HANDLERS[task]
    thread = threading.Thread(
        target=handler,
        args=(run_id,),
        daemon=True,
    )
    thread.start()
    logger.info("Dispatched %s via thread — run_id=%s", task, run_id)
