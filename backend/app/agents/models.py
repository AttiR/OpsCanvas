"""
OpsCanvas — Agent Output Models
=================================
Every agent returns one of these Pydantic models.
Typed boundaries at every handoff — failures caught here,
not silently propagated as malformed strings downstream.

Why Pydantic at agent boundaries:
    Claude returns JSON. Without validation, a missing field or wrong
    type silently corrupts the state and produces a confusing failure
    three nodes later. With Pydantic, the failure is immediate,
    specific, and recoverable.
"""

from typing import Literal
from pydantic import BaseModel, Field


# ── Triage agent output ───────────────────────────────────────────


class TriageResult(BaseModel):
    """
    Output of the Triage agent.
    Written into IncidentState.severity / affected_services / triage_reasoning.
    """

    severity: Literal["P1", "P2", "P3", "P4"] = Field(
        description=(
            "P1=critical/revenue impacting, "
            "P2=major degradation, "
            "P3=minor issue, "
            "P4=informational"
        )
    )
    affected_services: list[str] = Field(
        description="List of service names affected by this incident"
    )
    triage_reasoning: str = Field(
        description="One paragraph explaining the severity classification"
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Model confidence in severity classification (0-1)",
    )


# ── Researcher agent output ───────────────────────────────────────


class RunbookResult(BaseModel):
    """A single runbook result from Sourciq."""

    title: str
    answer: str
    citations: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class WebResult(BaseModel):
    """A single web search result from Tavily."""

    title: str
    url: str
    content: str
    score: float = Field(default=0.0, ge=0.0, le=1.0)


class ResearchResult(BaseModel):
    """
    Output of the Researcher agent.
    Written into IncidentState.runbooks_found / web_results.
    """

    runbooks_found: list[RunbookResult] = Field(default_factory=list)
    web_results: list[WebResult] = Field(default_factory=list)
    research_notes: str = Field(
        default="", description="Summary of what was found and what gaps remain"
    )


# ── Synthesiser agent output ──────────────────────────────────────


class IncidentSummary(BaseModel):
    """
    Output of the Synthesiser agent.
    Written into IncidentState.incident_summary / proposed_actions / draft_slack_msg.
    """

    incident_summary: str = Field(
        description="2-3 paragraph structured incident summary for stakeholders"
    )
    proposed_actions: list[str] = Field(
        description="Ordered list of immediate actions the team should take",
        min_length=1,
    )
    draft_slack_msg: str = Field(
        description=(
            "Ready-to-post Slack message. "
            "Includes severity, affected services, summary, and next actions. "
            "Under 400 characters."
        )
    )
