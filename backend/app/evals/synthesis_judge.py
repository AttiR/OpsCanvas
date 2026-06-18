"""③ Synthesis quality — LLM-as-judge against a rubric."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from app.agents.parsing import parse_llm_json

logger = logging.getLogger(__name__)

JUDGE_RUBRIC = """Score 0-1. The root-cause summary must:
(a) cite the specific KPI/alarm from the alert,
(b) name a plausible cause,
(c) propose at least one concrete action.
Penalise vague language ("something might be wrong") and hallucinated causes not grounded in the alert or research context.

Respond ONLY with JSON:
{"score": 0.0, "reasoning": "one sentence"}"""


def _build_judge_prompt(state: dict[str, Any]) -> str:
    return f"""Alert:
{json.dumps(state.get("alert_payload", {}), indent=2)}

Severity: {state.get("severity")}
Affected services: {state.get("affected_services", [])}
Research runbooks: {json.dumps(state.get("runbooks_found", []), indent=2)}
Web results: {json.dumps(state.get("web_results", []), indent=2)}

Incident summary:
{state.get("incident_summary", "")}

Proposed actions:
{json.dumps(state.get("proposed_actions", []), indent=2)}

{JUDGE_RUBRIC}"""


def parse_judge_score(raw_text: str) -> float:
    try:
        data = parse_llm_json(raw_text)
        score = float(data["score"])
        return max(0.0, min(1.0, score))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        match = re.search(r"0?\.\d+|1\.0|1|0", raw_text)
        if match:
            return max(0.0, min(1.0, float(match.group())))
        logger.warning("Could not parse judge score from: %s", raw_text[:200])
        return 0.0


def judge_synthesis(state: dict[str, Any]) -> float:
    """
    LLM-as-judge score for an incident summary.

    Requires ANTHROPIC_API_KEY. Returns 0.0-1.0.
    """
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY required for synthesis judge eval")

    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=os.environ.get("PRIMARY_MODEL", "claude-sonnet-4-5"),
        max_tokens=256,
        system="You are an SRE evaluation judge. Score incident summaries objectively.",
        messages=[{"role": "user", "content": _build_judge_prompt(state)}],
    )
    raw = response.content[0].text.strip()
    return parse_judge_score(raw)


def mean_score(scores: list[float]) -> float:
    if not scores:
        return 0.0
    return sum(scores) / len(scores)
