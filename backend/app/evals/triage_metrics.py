"""① Triage accuracy metrics."""

from __future__ import annotations

from typing import Any


def classification_accuracy(
    predictions: list[str],
    expected: list[str],
) -> float:
    if not predictions:
        return 0.0
    correct = sum(p == e for p, e in zip(predictions, expected, strict=True))
    return correct / len(predictions)


def confusion_matrix(
    predictions: list[str],
    expected: list[str],
    labels: list[str] | None = None,
) -> dict[str, dict[str, int]]:
    if labels is None:
        labels = sorted(set(predictions) | set(expected))

    matrix: dict[str, dict[str, int]] = {
        exp: {pred: 0 for pred in labels} for exp in labels
    }
    for pred, exp in zip(predictions, expected, strict=True):
        if exp in matrix and pred in matrix[exp]:
            matrix[exp][pred] += 1
    return matrix


def triage_report(
    predictions: list[str],
    expected: list[str],
    ids: list[str] | None = None,
) -> dict[str, Any]:
    per_case = []
    if ids is None:
        ids = [str(i) for i in range(len(predictions))]

    for case_id, pred, exp in zip(ids, predictions, expected, strict=True):
        per_case.append(
            {
                "id": case_id,
                "predicted": pred,
                "expected": exp,
                "correct": pred == exp,
            }
        )

    return {
        "accuracy": classification_accuracy(predictions, expected),
        "confusion_matrix": confusion_matrix(predictions, expected),
        "cases": per_case,
    }
