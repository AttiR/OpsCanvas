"""
OpsCanvas — Layer 6 reliability primitives
==========================================
Bounded loops, timeouts, retries with backoff, and primary→fallback model routing.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import anthropic
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.cost_meter import record_llm

logger = logging.getLogger(__name__)

_TRANSIENT_LLM_ERRORS = (
    anthropic.RateLimitError,
    anthropic.APIConnectionError,
    anthropic.InternalServerError,
    anthropic.APITimeoutError,
)

_TRANSIENT_HTTP_STATUS = {429, 500, 502, 503, 504}


def graph_recursion_limit() -> int:
    try:
        return int(os.environ.get("GRAPH_RECURSION_LIMIT", "25"))
    except ValueError:
        return 25


def max_feedback_loops() -> int:
    try:
        return int(os.environ.get("MAX_FEEDBACK_LOOPS", "3"))
    except ValueError:
        return 3


def node_timeout_seconds() -> float:
    try:
        return float(os.environ.get("NODE_TIMEOUT_SECONDS", "30"))
    except ValueError:
        return 30.0


def primary_model() -> str:
    return os.environ.get("PRIMARY_MODEL", "claude-sonnet-4-6")


def fallback_model() -> str:
    return os.environ.get("FALLBACK_MODEL", "claude-haiku-4-5-20251001")


def invoke_config(run_id: str) -> dict:
    """LangGraph invoke config: thread_id + recursion cap."""
    return {
        "configurable": {"thread_id": run_id},
        "recursion_limit": graph_recursion_limit(),
    }


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type(_TRANSIENT_LLM_ERRORS),
    reraise=True,
)
def _messages_create(client: anthropic.Anthropic, **kwargs: Any) -> Any:
    return client.messages.create(timeout=node_timeout_seconds(), **kwargs)


def call_llm(
    *,
    run_id: str,
    node: str,
    system: str,
    messages: list[dict[str, Any]],
    max_tokens: int,
) -> Any:
    """
    Call Anthropic with timeout, transient retries, and one fallback model attempt.
    """
    api_key = os.environ["ANTHROPIC_API_KEY"]
    client = anthropic.Anthropic(api_key=api_key)
    models = [primary_model(), fallback_model()]
    last_exc: Exception | None = None

    for idx, model in enumerate(models):
        try:
            response = _messages_create(
                client,
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
            )
            record_llm(run_id, node, model, response)
            if idx > 0:
                logger.warning(
                    "LLM fallback succeeded — run_id=%s node=%s model=%s",
                    run_id,
                    node,
                    model,
                )
            return response
        except Exception as exc:
            last_exc = exc
            if idx == 0:
                logger.warning(
                    "Primary model failed — run_id=%s node=%s: %s",
                    run_id,
                    node,
                    exc,
                )
                continue
            raise

    assert last_exc is not None
    raise last_exc


def is_transient_http_status(status_code: int) -> bool:
    return status_code in _TRANSIENT_HTTP_STATUS
