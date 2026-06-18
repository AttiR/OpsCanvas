"""Pytest defaults — in-memory LangGraph checkpoints (no Upstash required)."""

import os

os.environ.setdefault("OPSCANVAS_CHECKPOINTER", "memory")
