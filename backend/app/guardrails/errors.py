"""Raised when a hard guardrail blocks an unsafe action."""


class GuardrailError(Exception):
    """Code-level guardrail violation — not recoverable by retrying the LLM."""
