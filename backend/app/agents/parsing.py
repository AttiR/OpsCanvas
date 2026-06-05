"""Helpers for parsing structured LLM responses."""

import json
import re


def parse_llm_json(raw_text: str) -> dict:
    """Parse JSON from an LLM response, tolerating markdown code fences."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    # Fallback: extract first {...} block if extra prose surrounds JSON
    if not text.startswith("{"):
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            text = match.group(0)
    return json.loads(text)
