"""
Layer 4 — Per-incident cost meter and circuit breaker.

Tracks LLM + tool spend across all nodes and Lambda invocations (via Redis).
Raises CostBreakerError before the next charge when MAX_INCIDENT_USD is exceeded.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from app.core.redis_store import load_state, save_state

logger = logging.getLogger(__name__)

# USD per 1M tokens (input, output) — approximate Sonnet/Haiku list prices.
MODEL_PRICE_PER_MILLION: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5-20251001": (0.8, 4.0),
}

TOOL_PRICE_USD: dict[str, float] = {
    "tavily": 0.008,  # ~$8/1k searches list price; meter uses per-call estimate
}


class CostBreakerError(Exception):
    """Incident spend exceeded MAX_INCIDENT_USD — abort before next LLM/tool call."""


def max_incident_usd() -> float:
    raw = os.environ.get("MAX_INCIDENT_USD", "0.50")
    try:
        return float(raw)
    except ValueError:
        return 0.50


def price_llm(model: str, input_tokens: int, output_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICE_PER_MILLION.get(
        model,
        MODEL_PRICE_PER_MILLION["claude-sonnet-4-5"],
    )
    return (input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate


def price_tool(name: str, calls: int = 1) -> float:
    return TOOL_PRICE_USD.get(name, 0.0) * calls


class CostMeter:
    """Accumulates USD for one incident run; persisted in Redis state."""

    def __init__(self, run_id: str, state: dict[str, Any] | None = None):
        self.run_id = run_id
        data = state or {}
        self.usd = float(data.get("_cost_usd", 0.0))
        raw = data.get("_cost_breakdown") or {}
        self.breakdown: dict[str, dict[str, float]] = {
            k: dict(v) for k, v in raw.items()
        }

    def _node_bucket(self, node: str) -> dict[str, float]:
        if node not in self.breakdown:
            self.breakdown[node] = {"llm_usd": 0.0, "tool_usd": 0.0, "total_usd": 0.0}
        return self.breakdown[node]

    def add_llm(
        self, node: str, model: str, input_tokens: int, output_tokens: int
    ) -> float:
        cost = price_llm(model, input_tokens, output_tokens)
        self.usd += cost
        bucket = self._node_bucket(node)
        bucket["llm_usd"] = round(bucket["llm_usd"] + cost, 6)
        bucket["total_usd"] = round(bucket["llm_usd"] + bucket["tool_usd"], 6)
        logger.info(
            "Cost +LLM node=%s model=%s +$%.6f total=$%.4f run_id=%s",
            node,
            model,
            cost,
            self.usd,
            self.run_id,
        )
        if self.usd > max_incident_usd():
            raise CostBreakerError(
                f"incident exceeded ${max_incident_usd():.2f} (spent ${self.usd:.4f})"
            )
        return cost

    def add_tool(self, node: str, name: str, calls: int = 1) -> float:
        cost = price_tool(name, calls)
        self.usd += cost
        bucket = self._node_bucket(node)
        bucket["tool_usd"] = round(bucket["tool_usd"] + cost, 6)
        bucket["total_usd"] = round(bucket["llm_usd"] + bucket["tool_usd"], 6)
        logger.info(
            "Cost +tool node=%s tool=%s calls=%d +$%.6f total=$%.4f run_id=%s",
            node,
            name,
            calls,
            cost,
            self.usd,
            self.run_id,
        )
        if self.usd > max_incident_usd():
            raise CostBreakerError(
                f"incident exceeded ${max_incident_usd():.2f} (spent ${self.usd:.4f})"
            )
        return cost

    def persist(self) -> None:
        state = load_state(self.run_id) or {}
        state["_cost_usd"] = round(self.usd, 6)
        state["_cost_breakdown"] = self.breakdown
        save_state(self.run_id, state)

    @classmethod
    def load(cls, run_id: str) -> CostMeter:
        return cls(run_id, load_state(run_id))


def _tokens_from_response(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0
    return (
        int(getattr(usage, "input_tokens", 0) or 0),
        int(getattr(usage, "output_tokens", 0) or 0),
    )


def record_llm(
    run_id: str,
    node: str,
    model: str,
    response: Any,
) -> None:
    in_tok, out_tok = _tokens_from_response(response)
    meter = CostMeter.load(run_id)
    meter.add_llm(node, model, in_tok, out_tok)
    meter.persist()


def record_tool(run_id: str, node: str, name: str, calls: int = 1) -> None:
    meter = CostMeter.load(run_id)
    meter.add_tool(node, name, calls)
    meter.persist()


def cost_from_state(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "total_cost_usd": round(float(state.get("_cost_usd", 0.0)), 4),
        "node_costs": state.get("_cost_breakdown") or {},
    }
