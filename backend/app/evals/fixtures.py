"""Load evaluation datasets from the repo-root evals/ directory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

EVALS_ROOT = Path(__file__).resolve().parent.parent.parent.parent / "evals"


def load_alert(filename: str) -> dict[str, Any]:
    path = EVALS_ROOT / "alerts" / filename
    return json.loads(path.read_text())


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def load_triage_labels() -> list[dict[str, Any]]:
    rows = load_jsonl(EVALS_ROOT / "labels" / "triage_labels.jsonl")
    for row in rows:
        row["alert_payload"] = load_alert(row["alert_file"])
    return rows


def load_golden_incidents() -> list[dict[str, Any]]:
    rows = load_jsonl(EVALS_ROOT / "golden" / "incidents.jsonl")
    for row in rows:
        row["alert_payload"] = load_alert(row["alert_file"])
    return rows


def load_synthesis_cases() -> list[dict[str, Any]]:
    return load_jsonl(EVALS_ROOT / "golden" / "synthesis_cases.jsonl")
