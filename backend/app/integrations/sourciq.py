"""
OpsCanvas — Sourciq Integration
==================================
HTTP client for querying Sourciq (Agent 2) from the Researcher agent.

This is the portfolio coherence point: Agent 3 calls Agent 2 as a tool.
OpsCanvas uses Sourciq's live RAG API to find relevant runbooks for
each incident. The Researcher agent gets cited, confidence-scored answers
from indexed engineering documentation.

Why this matters architecturally:
    Most multi-agent systems treat knowledge retrieval as internal.
    This system treats Agent 2 as an external service — the correct
    production pattern. Sourciq could be replaced with any RAG API
    without changing OpsCanvas code.
"""

import logging
import os

import httpx

logger = logging.getLogger(__name__)

SOURCIQ_TIMEOUT = 15  # seconds — RAG pipeline can take ~2-3s


def query_sourciq(
    question: str,
    namespace: str = "kubernetes-docs",
    *,
    credential: str | None = None,
) -> dict:
    """
    Query Sourciq's /api/query endpoint.

    Args:
        question:   Natural language question about the incident
        namespace:  Sourciq document collection to search
        credential: Google id_token for auth (optional in dev mode)

    Returns:
        dict with keys: answer, citations, confidence_score, confidence_label
        Returns empty result dict on any failure — Researcher handles gracefully.
    """
    base_url = os.environ.get(
        "SOURCIQ_API_URL",
        "https://pqgvdsz0wc.execute-api.eu-north-1.amazonaws.com/prod",
    )

    headers = {"Content-Type": "application/json"}
    token = credential or os.environ.get("GOOGLE_ID_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip('"')}"
    else:
        logger.warning(
            "GOOGLE_ID_TOKEN not set — Sourciq will return 401. "
            "Sign in to Sourciq, copy the Bearer token from DevTools → Network → /api/query."
        )

    payload = {
        "question": question,
        "namespace": namespace,
    }

    try:
        with httpx.Client(timeout=SOURCIQ_TIMEOUT) as client:
            response = client.post(
                f"{base_url}/api/query",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        logger.info(
            "Sourciq query OK — confidence=%s chunks=%s",
            data.get("confidence_label"),
            data.get("chunks_used"),
        )
        return data

    except httpx.TimeoutException:
        logger.warning("Sourciq query timed out after %ss", SOURCIQ_TIMEOUT)
        return {}
    except httpx.HTTPStatusError as exc:
        logger.warning("Sourciq returned %s: %s", exc.response.status_code, exc)
        return {}
    except Exception as exc:
        logger.error("Sourciq query failed: %s", exc)
        return {}
