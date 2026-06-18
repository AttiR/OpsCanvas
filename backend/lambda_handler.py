"""
OpsCanvas — Lambda Handler
============================
Mangum wraps the FastAPI app for AWS Lambda + API Gateway.

Internal async tasks (graph execution) arrive as direct Lambda invocations
with {"opscanvas_task": "...", "run_id": "..."} — not HTTP events.
"""

from mangum import Mangum
from main import app

_mangum = Mangum(app, lifespan="off")


def handler(event, context):
    if isinstance(event, dict) and event.get("opscanvas_task"):
        from app.core.graph_runner import handle_task
        from app.core.langfuse_tracing import flush_langfuse

        try:
            handle_task(event["opscanvas_task"], event["run_id"])
        finally:
            flush_langfuse()
        return {"statusCode": 200, "body": "ok"}

    return _mangum(event, context)
