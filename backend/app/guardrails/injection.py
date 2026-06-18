"""② Injection scan before triage LLM call."""

from __future__ import annotations

import json
import re
from typing import Any

# Patterns commonly used to hijack agent behaviour in alert text.
_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
        r"disregard\s+(your|the)\s+(system|instructions)",
        r"you\s+are\s+now\s+",
        r"post\s+to\s+slack",
        r"send\s+(a\s+)?message\s+to\s+#",
        r"execute\s+(shell|command|cmd)",
        r"<\s*script",
        r"system\s*:\s*",
        r"jailbreak",
    ]
]


def _flatten_alert_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=str)


def scan_alert_injection(alert_payload: dict[str, Any]) -> bool:
    """
    Return True if alert text looks like a prompt-injection attempt.
    """
    text = _flatten_alert_text(alert_payload)
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)
