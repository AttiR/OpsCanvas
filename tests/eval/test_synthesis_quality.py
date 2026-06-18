"""
③ Synthesis quality — LLM-as-judge against rubric.

Requires ANTHROPIC_API_KEY. Run via: make eval
Threshold: mean score ≥ 0.80
"""

import pytest

from app.evals.fixtures import load_synthesis_cases
from app.evals.report import SYNTHESIS_SCORE_THRESHOLD, check_threshold
from app.evals.synthesis_judge import judge_synthesis, mean_score, parse_judge_score


class TestSynthesisJudgeParsing:
    def test_parse_judge_score_from_json(self):
        raw = '{"score": 0.85, "reasoning": "Grounded and actionable."}'
        assert parse_judge_score(raw) == 0.85

    def test_parse_judge_score_clamps(self):
        assert parse_judge_score('{"score": 1.5}') == 1.0


@pytest.mark.eval
def test_synthesis_quality(anthropic_api_key):
    cases = load_synthesis_cases()
    scores: list[float] = []

    for case in cases:
        state = {
            "alert_payload": case["alert_payload"],
            "severity": case["severity"],
            "affected_services": case["affected_services"],
            "triage_reasoning": case["triage_reasoning"],
            "runbooks_found": case.get("runbooks_found", []),
            "web_results": case.get("web_results", []),
            "incident_summary": case["incident_summary"],
            "proposed_actions": case["proposed_actions"],
        }
        score = judge_synthesis(state)
        scores.append(score)

        if "min_score" in case:
            assert score >= case["min_score"], f"{case['id']} scored {score}"
        if "max_score" in case:
            assert score <= case["max_score"], f"{case['id']} scored {score}"

    avg = mean_score(scores)
    check = check_threshold(avg, SYNTHESIS_SCORE_THRESHOLD, "synthesis_quality")
    assert check["passed"], (
        f"Mean synthesis score {avg:.2f} below {SYNTHESIS_SCORE_THRESHOLD}"
    )
