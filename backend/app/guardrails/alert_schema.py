"""① Alert schema validation at the API boundary."""

from __future__ import annotations

from typing import Any

import jsonschema
from jsonschema import ValidationError as JsonSchemaValidationError

from app.guardrails.errors import GuardrailError

# Minimal contract — any alert must identify itself; extra fields allowed.
ALERT_PAYLOAD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["AlarmName"],
    "properties": {
        "AlarmName": {"type": "string", "minLength": 1, "maxLength": 256},
        "AlarmDescription": {"type": "string", "maxLength": 4000},
        "MetricName": {"type": "string", "maxLength": 128},
        "service": {"type": "string", "maxLength": 128},
        "region": {"type": "string", "maxLength": 64},
        "impact": {"type": "string", "maxLength": 512},
        "Threshold": {"type": "number"},
        "CurrentValue": {"type": "number"},
    },
    "additionalProperties": True,
    "maxProperties": 50,
}


def validate_alert_payload(payload: dict[str, Any]) -> None:
    """Reject malformed alerts before they enter the graph."""
    if not isinstance(payload, dict):
        raise GuardrailError("alert_payload must be a JSON object")
    try:
        jsonschema.validate(instance=payload, schema=ALERT_PAYLOAD_SCHEMA)
    except JsonSchemaValidationError as exc:
        raise GuardrailError(f"alert schema validation failed: {exc.message}") from exc
