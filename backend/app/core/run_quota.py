"""
OpsCanvas — Run Quota
=======================
Enforces lifetime incident runs per Google account (Redis counter).

Optional per-email override via env (never commit real emails to code):
    QUOTA_OVERRIDE_EMAIL=you@gmail.com:20

Implementation:
    Key:   opscanvas:quota:{google_sub}
    Value: integer run count
    TTL:   none — lifetime means lifetime
"""

import logging
import os

import redis as redis_lib
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

MAX_RUNS = int(os.environ.get("ACCOUNT_RUN_LIMIT", "5"))
QUOTA_KEY_PREFIX = "opscanvas:quota:"


def _parse_quota_override() -> tuple[str, int] | None:
    """
    Parse QUOTA_OVERRIDE_EMAIL=email:limit from environment.
    Returns (email, limit) lowercased email, or None if unset/invalid.
    """
    raw = os.environ.get("QUOTA_OVERRIDE_EMAIL", "").strip()
    if not raw or ":" not in raw:
        return None
    email_part, limit_part = raw.rsplit(":", 1)
    email = email_part.strip().lower()
    try:
        limit = int(limit_part.strip())
    except ValueError:
        logger.warning("Invalid QUOTA_OVERRIDE_EMAIL limit — ignoring override")
        return None
    if not email or limit < 1:
        return None
    return email, limit


_override_boot = _parse_quota_override()
if _override_boot:
    logger.info(
        "QUOTA_OVERRIDE_EMAIL active — limit %d for matching account",
        _override_boot[1],
    )


def get_run_limit(email: str | None = None) -> int:
    """Return max runs for this account (default ACCOUNT_RUN_LIMIT)."""
    if email:
        override = _parse_quota_override()
        if override and email.strip().lower() == override[0]:
            return override[1]
    return MAX_RUNS


def _get_client() -> redis_lib.Redis:
    url = os.environ["UPSTASH_REDIS_URL"]
    token = os.environ["UPSTASH_REDIS_TOKEN"]
    return redis_lib.from_url(
        url,
        password=token,
        decode_responses=True,
    )


def get_run_count(google_sub: str) -> int:
    """Return how many runs this account has used."""
    key = f"{QUOTA_KEY_PREFIX}{google_sub}"
    try:
        client = _get_client()
        val = client.get(key)
        return int(val) if val is not None else 0
    except Exception as exc:
        logger.error("Failed to get run count for %s: %s", google_sub, exc)
        return 0


def check_and_increment(google_sub: str, email: str) -> int:
    """
    Atomically check quota and increment if allowed.

    Returns:
        New run count after increment.

    Raises:
        HTTPException 429 if quota exceeded
    """
    limit = get_run_limit(email)
    key = f"{QUOTA_KEY_PREFIX}{google_sub}"
    try:
        client = _get_client()
        new_count = client.incr(key)

        if new_count > limit:
            client.decr(key)
            logger.warning(
                "Quota exceeded — sub=%s email=%s count=%d limit=%d",
                google_sub,
                email,
                new_count - 1,
                limit,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "quota_exceeded",
                    "message": (
                        f"OpsCanvas allows {limit} lifetime incident runs per account. "
                        f"You have used all {limit}."
                    ),
                    "runs_used": limit,
                    "runs_limit": limit,
                },
            )

        logger.info(
            "Run %d/%d — sub=%s email=%s",
            new_count,
            limit,
            google_sub,
            email,
        )
        return new_count

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(
            "Quota check failed for sub=%s: %s — allowing run",
            google_sub,
            exc,
        )
        return 1


def get_remaining(google_sub: str, email: str | None = None) -> int:
    """Return how many runs are remaining for this account."""
    limit = get_run_limit(email)
    used = get_run_count(google_sub)
    return max(0, limit - used)
