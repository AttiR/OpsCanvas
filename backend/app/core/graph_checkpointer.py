"""
OpsCanvas — LangGraph Redis checkpointer
=========================================
Persists every node transition via LangGraph's RedisSaver so a graph paused
for human approval can resume on a fresh Lambda from the exact checkpoint.

Uses the same Upstash credentials as redis_store.py.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager

logger = logging.getLogger(__name__)

_setup_complete = False


def graph_thread_config(run_id: str) -> dict:
    """LangGraph configurable — thread_id + recursion_limit."""
    from app.core.reliability import invoke_config

    return invoke_config(run_id)


def _redis_url() -> str:
    return os.environ["UPSTASH_REDIS_URL"]


def _redis_connection_args() -> dict:
    return {"password": os.environ["UPSTASH_REDIS_TOKEN"]}


def _checkpoint_ttl_seconds() -> int | None:
    hours = os.environ.get("APPROVAL_TTL_HOURS")
    if not hours:
        return None
    try:
        return int(float(hours) * 3600)
    except ValueError:
        return None


@contextmanager
def graph_checkpointer():
    """
    Yield a LangGraph checkpointer for one graph execution.

    OPSCANVAS_CHECKPOINTER=memory forces in-memory checkpoints (tests).
    """
    mode = os.environ.get("OPSCANVAS_CHECKPOINTER", "redis").lower()
    if mode == "memory":
        from langgraph.checkpoint.memory import MemorySaver

        yield MemorySaver()
        return

    from langgraph.checkpoint.redis import RedisSaver

    ttl_seconds = _checkpoint_ttl_seconds()
    ttl = {"default_ttl": ttl_seconds} if ttl_seconds else None

    saver = RedisSaver(
        redis_url=_redis_url(),
        connection_args=_redis_connection_args(),
        ttl=ttl,
    )

    global _setup_complete
    if not _setup_complete:
        try:
            saver.setup()
            _setup_complete = True
        except Exception as exc:
            logger.warning("Redis checkpointer setup failed (will retry): %s", exc)

    try:
        yield saver
    finally:
        if saver._owns_its_client:
            saver._redis.close()
            pool = getattr(saver._redis, "connection_pool", None)
            if pool is not None:
                pool.disconnect()
