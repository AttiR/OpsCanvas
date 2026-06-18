"""Structured guardrail events for logs and Langfuse metadata."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("opscanvas.guardrails")


def log_guardrail(
    event: str, state: dict[str, Any] | None = None, **extra: Any
) -> None:
    payload = {"guardrail": event, **extra}
    if state:
        payload["run_id"] = state.get("run_id")
        payload["severity"] = state.get("severity")
    logger.warning("Guardrail triggered — %s", payload)
