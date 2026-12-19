"""Compact, explicit baseline snapshots; ordinary runs never overwrite a baseline."""

import json
from pathlib import Path
from typing import Any

from backend.app.evaluation.models import EvaluationRun


def save(run: EvaluationRun, path: Path) -> None:
    if run.failures:
        raise ValueError("Cannot establish an accepted baseline from a failing run")
    snapshot = run.model_dump(mode="json", exclude={"cases"})
    snapshot["interpretation"] = "Measured synthetic contracts; not a general model-quality score."
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents accidental replacement of accepted evidence.
    with path.open("x", encoding="utf-8") as file:
        json.dump(snapshot, file, indent=2, allow_nan=False)
        file.write("\n")


def compare(run: EvaluationRun, path: Path) -> list[str]:
    baseline: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    warnings = []
    if baseline["version"] != run.version or baseline["corpus_sha256"] != run.corpus_sha256:
        return ["Baseline methodology/corpus differs; timing comparisons are not comparable."]
    if baseline["environment"] != run.environment:
        warnings.append(
            "Baseline environment differs; investigate timing ratios before interpreting them."
        )
    current = run.metrics.get("performance", {})
    for size, previous in baseline["metrics"].get("performance", {}).items():
        if size not in current or "stages" not in previous:
            continue
        for stage, record in previous["stages"].items():
            now = current[size]["stages"].get(stage)
            if now and record["median_ms"] > 0 and now["median_ms"] / record["median_ms"] > 2:
                warnings.append(
                    f"Performance investigation: {size} rows / {stage} median exceeds "
                    "2x baseline; advisory only, not a contract failure."
                )
    return warnings
