"""
OpsCanvas — Researcher Agent
===============================
Gathers context for the incident from two sources:
  1. Sourciq (Agent 2) — searches indexed engineering runbooks
  2. Tavily — searches the web for status pages, known issues, GitHub issues

Input:  IncidentState (reads severity, affected_services, alert_payload)
Output: ResearchResult (Pydantic) → written to state

Search strategy:
    For each affected service, the agent:
    - Queries Sourciq for the relevant runbook
    - Searches Tavily for "service_name incident" + "service_name status"
    Results are deduplicated and ranked by relevance score.

Why both sources:
    Sourciq has your internal runbooks — specific, authoritative, cited.
    Tavily has external context — upstream outages, known bugs, community fixes.
    Internal knowledge alone misses upstream failures.
    External knowledge alone misses your team's specific procedures.
"""

import json
import logging
import os

from langfuse import observe
from tavily import TavilyClient
from tenacity import retry, stop_after_attempt, wait_exponential

from app.agents.models import RunbookResult, WebResult
from app.agents.parsing import parse_llm_json
from app.core.langfuse_tracing import annotate_node
from app.core.cost_meter import record_tool
from app.core.reliability import call_llm
from app.graph.state import IncidentState
from app.guardrails.audit import log_guardrail
from app.integrations.sourciq import query_sourciq

logger = logging.getLogger(__name__)

# Maximum results per source to keep context manageable
MAX_RUNBOOKS = 3
MAX_WEB = 5

RESEARCHER_SYSTEM_PROMPT = """You are an expert SRE researcher agent.

Given an incident's severity and affected services, you have already gathered:
- Runbook results from internal documentation (Sourciq RAG system)
- Web search results from status pages and known issue trackers

Your job is to write research_notes: a concise summary of what you found
and what gaps remain. This will help the Synthesiser agent write the incident summary.

Focus on:
- Relevant runbook procedures found
- Any upstream service outages found
- Known issues or recent changes that could explain the incident
- What information is missing

Respond with a JSON object:
{
  "research_notes": "2-3 paragraph summary of findings and gaps"
}

Respond ONLY with the JSON object."""


def _build_search_queries(state: IncidentState) -> list[str]:
    """Build targeted search queries from the incident context."""
    services = state.get("affected_services", [])
    payload = state.get("alert_payload", {})

    queries = []

    # Per-service queries
    for svc in services[:3]:  # cap at 3 services
        queries.append(f"{svc} incident outage")
        queries.append(f"{svc} status page")

    # Extract error codes or alarm names from payload
    for key in ["AlarmName", "errorCode", "error", "message"]:
        val = payload.get(key)
        if val and isinstance(val, str):
            queries.append(f"{val} fix solution")
            break

    return queries[:5]  # cap total queries to stay within Tavily free tier


def _query_sourciq_for_incident(state: IncidentState) -> list[RunbookResult]:
    """Query Sourciq for each affected service."""
    services = state.get("affected_services", [])
    payload = state.get("alert_payload", {})
    results = []

    # Build a focused question from the incident context
    alarm_name = payload.get("AlarmName", "")
    if alarm_name:
        question = f"What is the recovery procedure for {alarm_name}?"
    elif services:
        question = (
            f"What is the runbook for incidents affecting {', '.join(services[:2])}?"
        )
    else:
        question = "What are the general incident response procedures?"

    logger.info("Querying Sourciq: %s", question)
    data = query_sourciq(question)

    if data and data.get("answer"):
        citations = [c.get("citation", "") for c in data.get("citations", [])]
        results.append(
            RunbookResult(
                title=f"Runbook: {question[:60]}",
                answer=data["answer"],
                citations=citations[:3],
                confidence=data.get("confidence_score", 0.0),
            )
        )

    return results[:MAX_RUNBOOKS]


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
def _tavily_search(client: TavilyClient, query: str) -> dict:
    return client.search(query, max_results=2)


def _search_web(
    queries: list[str],
    run_id: str,
    state: IncidentState,
) -> tuple[list[WebResult], bool]:
    """
    Search Tavily for each query.

    Returns (results, degraded). degraded=True when Tavily is unavailable.
    """
    api_key = os.environ.get("TAVILY_API_KEY", "")
    if not api_key:
        logger.warning("TAVILY_API_KEY not set — skipping web search")
        return [], True

    client = TavilyClient(api_key=api_key)
    results: list[WebResult] = []
    tavily_calls = 0
    degraded = False

    try:
        for query in queries[:3]:  # cap API calls
            try:
                response = _tavily_search(client, query)
                tavily_calls += 1
                for item in response.get("results", []):
                    results.append(
                        WebResult(
                            title=item.get("title", ""),
                            url=item.get("url", ""),
                            content=item.get("content", "")[:500],
                            score=item.get("score", 0.0),
                        )
                    )
            except Exception as exc:
                logger.warning("Tavily query failed for '%s': %s", query, exc)
                degraded = True
                continue
    except Exception as exc:
        logger.error("Tavily search unavailable — run_id=%s: %s", run_id, exc)
        log_guardrail("tavily_unavailable_degraded", state)
        return [], True

    if degraded and not results:
        log_guardrail("tavily_unavailable_degraded", state)

    # Deduplicate by URL, sort by score
    seen: set[str] = set()
    deduped = []
    for r in sorted(results, key=lambda x: x.score, reverse=True):
        if r.url not in seen:
            seen.add(r.url)
            deduped.append(r)

    if tavily_calls:
        record_tool(run_id, "researcher", "tavily", tavily_calls)

    return deduped[:MAX_WEB], degraded and not deduped


def _synthesise_research_notes(
    state: IncidentState,
    runbooks: list[RunbookResult],
    web: list[WebResult],
) -> str:
    """Ask Claude to summarise what was found."""
    if not runbooks and not web:
        return "No relevant runbooks or web results found for this incident."

    context_parts = []

    if runbooks:
        context_parts.append("## Runbook results")
        for r in runbooks:
            context_parts.append(f"**{r.title}** (confidence: {r.confidence:.0%})")
            context_parts.append(r.answer[:400])

    if web:
        context_parts.append("## Web search results")
        for r in web[:3]:
            context_parts.append(f"**{r.title}** — {r.url}")
            context_parts.append(r.content[:200])

    context = "\n\n".join(context_parts)

    response = call_llm(
        run_id=state["run_id"],
        node="researcher",
        system=RESEARCHER_SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Incident: severity={state.get('severity')} "
                    f"services={state.get('affected_services')}\n\n"
                    f"Research gathered:\n{context}"
                ),
            }
        ],
        max_tokens=512,
    )

    try:
        data = parse_llm_json(response.content[0].text)
        return data.get("research_notes", "")
    except (json.JSONDecodeError, KeyError):
        return response.content[0].text.strip()


@observe(name="researcher")
def run_researcher(state: IncidentState) -> dict:
    """
    LangGraph node function.

    Args:
        state: Current IncidentState

    Returns:
        dict with keys: runbooks_found, web_results, degraded
    """
    logger.info("Researcher agent starting — run_id=%s", state["run_id"])
    annotate_node("researcher", severity=state.get("severity"))

    # 1. Query Sourciq for runbooks
    runbooks = _query_sourciq_for_incident(state)
    logger.info("Sourciq returned %d runbook(s)", len(runbooks))

    # 2. Build web search queries
    queries = _build_search_queries(state)

    # 3. Search Tavily (degrade gracefully on failure)
    web_results, degraded = _search_web(queries, state["run_id"], state)
    logger.info(
        "Tavily returned %d result(s) degraded=%s",
        len(web_results),
        degraded,
    )

    # 4. Synthesise research notes (stored in state on Day 2)
    _synthesise_research_notes(state, runbooks, web_results)

    logger.info("Researcher complete — run_id=%s", state["run_id"])

    updates: dict = {
        "runbooks_found": [r.model_dump() for r in runbooks],
        "web_results": [r.model_dump() for r in web_results],
    }
    if degraded:
        updates["degraded"] = True
        updates["triage_confidence"] = min(state.get("triage_confidence") or 1.0, 0.5)
    return updates
