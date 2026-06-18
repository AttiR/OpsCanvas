"""
OpsCanvas — Redis State Store
================================
Persists LangGraph interrupt state to Upstash Redis.

Why Redis persistence is required:
    LangGraph's interrupt() mechanism pauses the graph and waits for
    human input. When deployed on AWS Lambda, the function invocation
    that triggers the interrupt terminates. The next invocation —
    triggered by the human's approval/rejection — must be able to
    resume the graph from exactly the same state.

    Without Redis, the state is lost between Lambda cold starts.
    With Redis, the state is serialised to JSON, stored with a TTL,
    and deserialized on the next invocation.

Key schema:
    opscanvas:run:{run_id} → JSON-serialised IncidentState
    TTL: APPROVAL_TTL_HOURS + 2h buffer (see run_state_ttl_seconds)

Upstash specifics:
    - Uses UPSTASH_REDIS_URL + UPSTASH_REDIS_TOKEN from environment
    - ssl=True required (Upstash is HTTPS-only)
    - decode_responses=True for clean string handling
"""

import json
import logging
import os
from typing import Any

import redis as redis_lib

logger = logging.getLogger(__name__)

# Key prefix and TTL
KEY_PREFIX = "opscanvas:run:"
SENT_KEY_PREFIX = "opscanvas:sent:"
SENT_TTL_SECONDS = 86_400  # 24 hours — idempotent Slack delivery


def run_state_ttl_seconds() -> int:
    """Redis TTL for opscanvas:run:* — approval window plus a short grace period."""
    from app.core.approval_ttl import approval_ttl_hours

    return approval_ttl_hours() * 3600 + 7200  # +2h after approval deadline


def _get_client() -> redis_lib.Redis:
    """Create a Redis client from environment variables."""
    url = os.environ["UPSTASH_REDIS_URL"]
    token = os.environ["UPSTASH_REDIS_TOKEN"]
    return redis_lib.from_url(
        url,
        password=token,
        decode_responses=True,
    )


def save_state(run_id: str, state: dict[str, Any]) -> None:
    """
    Persist incident state to Redis.

    Args:
        run_id: Unique incident run identifier (UUID)
        state:  IncidentState dict to serialise

    Raises:
        Logs error and returns — never raises to caller.
        A Redis write failure should not crash the agent pipeline.
    """
    key = f"{KEY_PREFIX}{run_id}"
    try:
        client = _get_client()
        client.setex(
            name=key,
            time=run_state_ttl_seconds(),
            value=json.dumps(state, default=str),
        )
        logger.info("State saved — run_id=%s key=%s", run_id, key)
    except Exception as exc:
        logger.error("Failed to save state run_id=%s: %s", run_id, exc)


def load_state(run_id: str) -> dict[str, Any] | None:
    """
    Load incident state from Redis.

    Args:
        run_id: Unique incident run identifier

    Returns:
        IncidentState dict if found, None if expired or not found.
    """
    key = f"{KEY_PREFIX}{run_id}"
    try:
        client = _get_client()
        raw = client.get(key)
        if raw is None:
            logger.warning("State not found — run_id=%s (expired or invalid)", run_id)
            return None
        state = json.loads(raw)
        logger.info("State loaded — run_id=%s", run_id)
        return state
    except Exception as exc:
        logger.error("Failed to load state run_id=%s: %s", run_id, exc)
        return None


def delete_state(run_id: str) -> None:
    """
    Delete incident state from Redis after the run completes.

    Args:
        run_id: Unique incident run identifier
    """
    key = f"{KEY_PREFIX}{run_id}"
    try:
        client = _get_client()
        client.delete(key)
        logger.info("State deleted — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Failed to delete state run_id=%s: %s", run_id, exc)


def slack_sent_key(run_id: str) -> str:
    return f"{SENT_KEY_PREFIX}{run_id}"


def is_slack_sent(run_id: str) -> bool:
    """True if Slack was already posted for this incident (resume is a no-op)."""
    try:
        client = _get_client()
        return client.get(slack_sent_key(run_id)) is not None
    except Exception as exc:
        logger.error("Failed to check slack sent run_id=%s: %s", run_id, exc)
        return False


def mark_slack_sent(run_id: str, message_ts: str = "1") -> None:
    """Record successful Slack delivery with TTL."""
    try:
        client = _get_client()
        client.setex(slack_sent_key(run_id), SENT_TTL_SECONDS, message_ts)
        logger.info("Slack delivery recorded — run_id=%s", run_id)
    except Exception as exc:
        logger.error("Failed to mark slack sent run_id=%s: %s", run_id, exc)


def list_pending_runs() -> list[str]:
    """
    Return all run_ids currently awaiting human review.
    Used by the dashboard to show pending incidents.

    Returns:
        List of run_id strings.
    """
    try:
        client = _get_client()
        keys = client.keys(f"{KEY_PREFIX}*")
        return [k.replace(KEY_PREFIX, "") for k in keys]
    except Exception as exc:
        logger.error("Failed to list pending runs: %s", exc)
        return []
