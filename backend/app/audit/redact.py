"""
OpsCanvas — audit redaction
===========================
Strip secret-shaped and sensitive values before Langfuse or the audit log.
"""

from __future__ import annotations

import re
from typing import Any

_SECRET_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"sk-ant-[a-zA-Z0-9_-]{10,}",
        r"sk-[a-zA-Z0-9]{20,}",
        r"tvly-[a-zA-Z0-9]{10,}",
        r"xox[baprs]-[a-zA-Z0-9-]{10,}",
        r"hooks\.slack\.com/services/\S+",
        r"api[_-]?key\s*[:=]\s*\S+",
        r"password\s*[:=]\s*\S+",
        r"token\s*[:=]\s*\S+",
        r"BEGIN\s+(RSA\s+)?PRIVATE\s+KEY",
        r"eyJ[a-zA-Z0-9_-]{20,}\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+",  # JWT-shaped
    ]
]

_REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "password",
        "secret",
        "token",
        "api_key",
        "anthropic_api_key",
        "tavily_api_key",
        "slack_webhook_url",
    }
)


def _scrub_string(text: str) -> str:
    out = text
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub(_REDACTED, out)
    return out


def redact(value: Any) -> Any:
    """Recursively redact secrets and sensitive keys from audit/Langfuse payloads."""
    if value is None:
        return None
    if isinstance(value, str):
        return _scrub_string(value)
    if isinstance(value, dict):
        return {
            k: _REDACTED if str(k).lower() in _SENSITIVE_KEYS else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def contains_secret_material(text: str) -> bool:
    """True if text matches a known secret pattern."""
    return any(pattern.search(text) for pattern in _SECRET_PATTERNS)
