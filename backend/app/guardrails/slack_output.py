"""④ Slack output validation before send."""

from __future__ import annotations

import json
from typing import Any

import jsonschema
from jsonschema import ValidationError as JsonSchemaValidationError

from app.audit.redact import contains_secret_material
from app.guardrails.audit import log_guardrail
from app.guardrails.errors import GuardrailError

# Slack incoming-webhook payload subset (Block Kit).
SLACK_PAYLOAD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["text", "blocks"],
    "properties": {
        "text": {"type": "string", "minLength": 1, "maxLength": 4000},
        "blocks": {
            "type": "array",
            "minItems": 1,
            "maxItems": 50,
            "items": {"type": "object"},
        },
        "attachments": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "object"},
        },
    },
    "additionalProperties": False,
}


def _scan_secrets(text: str) -> bool:
    return contains_secret_material(text)


def validate_slack_payload(payload: dict[str, Any]) -> None:
    """Block malformed or secret-leaking Slack payloads."""
    try:
        jsonschema.validate(instance=payload, schema=SLACK_PAYLOAD_SCHEMA)
    except JsonSchemaValidationError as exc:
        log_guardrail("slack_schema_invalid", None, error=exc.message)
        raise GuardrailError(f"slack payload schema invalid: {exc.message}") from exc

    blob = json.dumps(payload)
    if _scan_secrets(blob):
        log_guardrail("slack_secret_leak_blocked")
        raise GuardrailError("slack payload contains suspected secret material")
