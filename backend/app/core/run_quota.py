"""
OpsCanvas — Run Quota
=======================
Enforces 5 lifetime incident runs per Google account.

Why 5 runs:
    OpsCanvas is a portfolio demonstration. Unlimited runs would
    exhaust API credits and Redis storage. 5 runs is enough for
    a recruiter or client to experience the full pipeline several
    times without blocking legitimate evaluation.

Implementation:
    Key:   opscanvas:quota:{google_sub}
    Value: integer run count (0–5)
    TTL:   none — lifetime means lifetime

Atomic enforcement:
    Uses Redis INCR which is atomic — no race condition possible
    even if two requests arrive simultaneously from the same user.
    INCR returns the new value. If new value > MAX_RUNS we
    immediately decrement and raise 429. This prevents over-counting.

Why Google sub not email:
    Google sub (subject) is the stable unique identifier for a Google
    account. Email can change. Sub never changes for the lifetime of
    the account.
"""

import logging
import os

import redis as redis_lib
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

MAX_RUNS = 5
QUOTA_KEY_PREFIX = "opscanvas:quota:"


def _get_client() -> redis_lib.Redis:
    url = os.environ["UPSTASH_REDIS_URL"]
    token = os.environ["UPSTASH_REDIS_TOKEN"]
    return redis_lib.from_url(
        url,
        password=token,
        decode_responses=True,
    )


def get_run_count(google_sub: str) -> int:
    """
    Return how many runs this account has used.

    Args:
        google_sub: Google account subject identifier

    Returns:
        Current run count (0–MAX_RUNS). Returns 0 on Redis error.
    """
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

    Args:
        google_sub: Google account subject identifier
        email:      User email for logging

    Returns:
        New run count after increment (1 through MAX_RUNS)

    Raises:
        HTTPException 429 if quota exceeded
        HTTPException 503 if Redis unavailable
    """
    key = f"{QUOTA_KEY_PREFIX}{google_sub}"
    try:
        client = _get_client()
        new_count = client.incr(key)  # atomic — returns new value

        if new_count > MAX_RUNS:
            # Immediately undo the increment — don't count this attempt
            client.decr(key)
            logger.warning(
                "Quota exceeded — sub=%s email=%s count=%d",
                google_sub,
                email,
                new_count - 1,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "quota_exceeded",
                    "message": f"OpsCanvas allows {MAX_RUNS} lifetime incident runs per account. You have used all {MAX_RUNS}.",
                    "runs_used": MAX_RUNS,
                    "runs_limit": MAX_RUNS,
                    "contact": "atti.rehmman@gmail.com",
                },
            )

        logger.info(
            "Run %d/%d — sub=%s email=%s",
            new_count,
            MAX_RUNS,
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
        # Redis failure → allow the run rather than blocking the user
        # Better to allow an extra run than block a legitimate user
        return 1


def get_remaining(google_sub: str) -> int:
    """Return how many runs are remaining for this account."""
    used = get_run_count(google_sub)
    return max(0, MAX_RUNS - used)
