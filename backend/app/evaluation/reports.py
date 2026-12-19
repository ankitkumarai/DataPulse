"""Portable finite JSON and Markdown, generated from one result object."""

import json
from pathlib import Path

from backend.app.evaluation.models import EvaluationRun


def markdown(run: EvaluationRun) -> str:
    lines = [
        f"# DataForge-AI evaluation {run.version}",
        "",
        f"Run: `{run.run_id}`. Corpus SHA-256: `{run.corpus_sha256}`.",
        "",
        "## Executive summary",
        "",
        json.dumps(run.summary, sort_keys=True),
        "",
        "Measured results cover this synthetic corpus only; they are not general AI accuracy.",
        "",
        "| Component | Pass | Fail | Warning | Skip |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for component in sorted({case.component for case in run.cases}):
        cases = [c for c in run.cases if c.component == component]
        counts = [
            sum(c.status == status for c in cases) for status in ("pass", "fail", "warning", "skip")
        ]
        lines.append(f"| {component} | " + " | ".join(map(str, counts)) + " |")
    lines += [
        "",
        "## Metrics and acceptance",
        "",
        "```json",
        json.dumps(
            {k: v for k, v in run.metrics.items() if k not in {"performance", "regression_matrix"}},
            indent=2,
        ),
        "```",
    ]
    lines += [
        "",
        "## Performance",
        "",
        "Times are milliseconds. First-call cold means process-local, not an OS cache flush.",
        "p95 uses nearest rank; three samples are a baseline, not a tail-latency estimate.",
        "",
        "| Rows | Stage | Cold | Warm median | Median | p95 |",
        "| ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for size, measurement in run.metrics.get("performance", {}).items():
        for stage, timing in measurement["stages"].items():
            values = [timing[k] for k in ("cold_ms", "warm_median_ms", "median_ms", "p95_ms")]
            lines.append(
                f"| {size} | {stage} | "
                + " | ".join(f"{v:.2f}" if v is not None else "N/A" for v in values)
                + " |"
            )
        lines.append(
            f"\n{size} rows: peak traced Python allocations during profiling = "
            f"{measurement['profiling_peak_python_bytes']:,} bytes.\n"
        )
    lines += [
        "",
        "## Regression matrix",
        "",
        "A check means at least one explicit evaluation contract, not exhaustive coverage.",
        "",
    ]
    components = [
        "profiling",
        "quality",
        "decision",
        "cleaning",
        "eda",
        "visualization",
        "insights",
        "report",
        "dashboard",
        "pdf",
        "ask_execution",
    ]
    lines += [
        "| Dataset | " + " | ".join(components) + " |",
        "| --- | " + " | ".join("---" for _ in components) + " |",
    ]
    for name, covered in run.metrics.get("regression_matrix", {}).items():
        lines.append(
            f"| {name} | " + " | ".join("yes" if c in covered else "-" for c in components) + " |"
        )
    lines += ["", "## Failures", ""]
    for case in run.cases:
        if case.status == "fail":
            lines.append(
                f"- `{case.case_id}` ({case.failure_class}): {case.error}; "
                f"expected `{case.expected}`, observed `{case.actual}`."
            )
    if not run.failures:
        lines.append("None.")
    lines += ["", "## Warnings and limitations", ""] + [f"- {w}" for w in run.warnings]
    lines += ["", "## Environment", "", "```json", json.dumps(run.environment, indent=2), "```", ""]
    return "\n".join(lines)


def write(run: EvaluationRun, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.json").write_text(run.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (directory / "report.md").write_text(markdown(run), encoding="utf-8")
