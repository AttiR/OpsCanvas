"""
OpsCanvas — pending approval TTL
=================================
Incidents awaiting human review auto-expire after APPROVAL_TTL_HOURS.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def approval_ttl_hours() -> int:
    try:
        return int(os.environ.get("APPROVAL_TTL_HOURS", "10"))
    except ValueError:
        return 10


def _parse_utc(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return None


def is_approval_expired(state: dict) -> bool:
    """True when awaiting_review and older than APPROVAL_TTL_HOURS."""
    if state.get("_status") != "awaiting_review":
        return False
    since_raw = state.get("_awaiting_review_since")
    if not since_raw:
        return False
    since = _parse_utc(since_raw)
    if since is None:
        return False
    age_hours = (datetime.now(timezone.utc) - since).total_seconds() / 3600
    return age_hours >= approval_ttl_hours()


def expire_pending_approval(run_id: str, state: dict) -> dict:
    """Mark incident expired and log."""
    expired = {
        **state,
        "_status": "expired",
        "_error": (
            f"Approval not received within {approval_ttl_hours()} hours — incident expired"
        ),
    }
    logger.warning(
        "Pending approval expired — run_id=%s since=%s",
        run_id,
        state.get("_awaiting_review_since"),
    )
    return expired
