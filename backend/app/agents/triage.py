"""
OpsCanvas — Triage Agent
==========================
Classifies incoming alert severity and identifies affected services.

Input:  IncidentState (reads alert_payload)
Output: TriageResult (Pydantic) → written to state

Severity scale:
    P1 — Critical. Revenue impacting or full outage. Page everyone.
    P2 — Major degradation. Significant user impact. Immediate response.
    P3 — Minor issue. Limited impact. Handle during business hours.
    P4 — Informational. No user impact. Auto-close, no human needed.

Why P4 auto-closes:
    The conditional edge after Triage checks severity.
    P4 → graph routes directly to END without human review.
    P1/P2/P3 → continue to Researcher.
    This is the correct pattern: not every alert needs human attention.
"""

import json
import logging

from langfuse import observe
from pydantic import ValidationError

from app.agents.models import TriageResult
from app.agents.parsing import parse_llm_json
from app.core.reliability import call_llm
from app.core.langfuse_tracing import annotate_node
from app.graph.state import IncidentState
from app.guardrails.audit import log_guardrail
from app.guardrails.injection import scan_alert_injection

logger = logging.getLogger(__name__)

TRIAGE_SYSTEM_PROMPT = """You are an expert SRE triage agent.

Your job is to analyse an incoming alert and classify its severity.

Severity scale:
- P1: Critical — full outage, revenue impact, data loss risk. All hands.
- P2: Major — significant degradation, many users affected. Immediate response.
- P3: Minor — limited impact, workaround available. Business hours response.
- P4: Informational — no user impact, monitoring noise. Auto-close.

You must respond with a JSON object matching this exact schema:
{
  "severity": "P1" | "P2" | "P3" | "P4",
  "affected_services": ["service_name_1", "service_name_2"],
  "triage_reasoning": "One paragraph explaining your severity classification.",
  "confidence": 0.0 to 1.0
}

Be specific about affected services. Use lowercase kebab-case names
(e.g. payment-service, api-gateway) derived from the alert.
Your reasoning must justify why you chose that severity level.
Respond ONLY with the JSON object — no preamble, no explanation outside the JSON."""


@observe(name="triage")
def run_triage(state: IncidentState) -> dict:
    """
    LangGraph node function — takes state, returns dict of updates.

    Args:
        state: Current IncidentState

    Returns:
        dict with keys: severity, affected_services, triage_reasoning
        These are merged into IncidentState by LangGraph.
    """
    logger.info("Triage agent starting — run_id=%s", state["run_id"])

    alert_payload = state["alert_payload"]
    alert_source = state["alert_source"]
    annotate_node("triage", alert_source=alert_source)

    if scan_alert_injection(alert_payload):
        log_guardrail("injection_scan_blocked", state)
        return {
            "severity": "P2",
            "affected_services": ["unknown"],
            "triage_reasoning": (
                "Guardrail: alert text matched injection patterns. "
                "Escalating for human review without LLM triage."
            ),
            "triage_confidence": 0.0,
            "injection_detected": True,
        }

    # Format the alert for Claude
    user_message = f"""Alert source: {alert_source}

Alert payload:
{json.dumps(alert_payload, indent=2)}

Classify the severity of this alert and identify affected services."""

    # Call Claude with structured output
    response = call_llm(
        run_id=state["run_id"],
        node="triage",
        system=TRIAGE_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
        max_tokens=512,
    )

    raw_text = response.content[0].text.strip()
    logger.debug("Triage raw response: %s", raw_text)

    # Parse and validate (Claude often wraps JSON in ``` fences)
    try:
        data = parse_llm_json(raw_text)
        result = TriageResult(**data)
    except (json.JSONDecodeError, ValidationError) as exc:
        logger.error("Triage output validation failed: %s", exc)
        # Graceful degradation — default to P2 so the incident is not dropped
        result = TriageResult(
            severity="P2",
            affected_services=["unknown"],
            triage_reasoning=f"Triage validation failed: {exc}. Defaulting to P2.",
            confidence=0.3,
        )

    logger.info(
        "Triage complete — severity=%s confidence=%s services=%s",
        result.severity,
        result.confidence,
        result.affected_services,
    )

    return {
        "severity": result.severity,
        "affected_services": result.affected_services,
        "triage_reasoning": result.triage_reasoning,
        "triage_confidence": result.confidence,
        "injection_detected": False,
    }
