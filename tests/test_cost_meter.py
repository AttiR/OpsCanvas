"""Layer 4 cost meter tests — zero external API calls."""

import os
from unittest.mock import MagicMock, patch

import pytest

from app.core.cost_meter import (
    CostBreakerError,
    CostMeter,
    price_llm,
    record_llm,
)


class TestPricing:
    def test_price_llm_sonnet(self):
        cost = price_llm("claude-sonnet-4-5", 1000, 500)
        assert cost > 0
        assert cost < 0.05


class TestCostMeter:
    def test_add_llm_accumulates_breakdown(self):
        meter = CostMeter("run-1", {"_cost_usd": 0.0, "_cost_breakdown": {}})
        meter.add_llm("triage", "claude-sonnet-4-5", 1000, 200)
        assert meter.usd > 0
        assert "triage" in meter.breakdown
        assert meter.breakdown["triage"]["llm_usd"] > 0

    def test_add_tool_tracks_researcher(self):
        meter = CostMeter("run-1")
        meter.add_tool("researcher", "tavily", calls=3)
        assert meter.breakdown["researcher"]["tool_usd"] > 0

    def test_circuit_breaker_raises(self, monkeypatch):
        monkeypatch.setenv("MAX_INCIDENT_USD", "0.0001")
        meter = CostMeter("run-1")
        with pytest.raises(CostBreakerError, match="exceeded"):
            meter.add_llm("synthesiser", "claude-sonnet-4-5", 50_000, 50_000)

    def test_persist_round_trip(self):
        run_id = "cost-test-run"
        with patch("app.core.cost_meter.load_state") as mock_load, patch(
            "app.core.cost_meter.save_state"
        ) as mock_save:
            mock_load.return_value = {}
            meter = CostMeter.load(run_id)
            meter.add_llm("triage", "claude-sonnet-4-5", 500, 100)
            meter.persist()
            assert mock_save.called
            saved = mock_save.call_args[0][1]
            assert saved["_cost_usd"] > 0
            assert "triage" in saved["_cost_breakdown"]


class TestRecordLlm:
    def test_record_llm_from_anthropic_response(self):
        response = MagicMock()
        response.usage.input_tokens = 1000
        response.usage.output_tokens = 250

        with patch("app.core.cost_meter.CostMeter.load") as mock_load:
            meter = CostMeter("r1")
            mock_load.return_value = meter
            with patch.object(meter, "persist"):
                record_llm("r1", "triage", "claude-sonnet-4-5", response)
        assert meter.usd > 0
