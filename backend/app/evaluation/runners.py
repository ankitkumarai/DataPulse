"""Run isolated evaluations; collect failures without changing production behavior."""

import platform
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.app.evaluation import EVALUATION_VERSION
from backend.app.evaluation.assertions import Recorder
from backend.app.evaluation.benchmarks import evaluate_domain
from backend.app.evaluation.datasets import corpus, digest, manifest
from backend.app.evaluation.determinism import replay
from backend.app.evaluation.fixtures import decisions, execution, thresholds
from backend.app.evaluation.golden import golden
from backend.app.evaluation.metrics import classification
from backend.app.evaluation.models import EvaluationRun
from backend.app.evaluation.performance import measure
from backend.app.evaluation.summary import task_metrics
from backend.app.evaluation.visual_benchmarks import boundaries

LIMITATIONS = [
    "Synthetic datasets do not represent every real-world dataset.",
    "Semantic labels are explicit heuristic expectations, not universal truth.",
    "Chart usefulness includes subjective aspects; selection contracts alone are measured.",
    "Ask results are limited to the declared English grammar and question distribution.",
    "PDF structure and text checks do not fully evaluate visual quality.",
    "Performance depends on hardware, caches and environment; no timing gate is imposed.",
    "LLM narrative quality is not measured; providers are disabled or synthetic boundary stubs.",
    "Resource metadata admission tests do not claim full 2-million-cell computation coverage.",
    "Memory reports Python allocations during profiling, not process RSS or all native memory.",
]


def run(*, performance: bool = False, repetitions: int = 3) -> EvaluationRun:
    started = datetime.now(UTC)
    rec = Recorder()
    fixtures = corpus()
    artifacts: dict[str, dict[str, Any]] = {}
    for name, spec in fixtures.items():
        try:
            artifacts[name] = evaluate_domain(name, spec, rec)
            replay(name, spec, artifacts[name], rec, repetitions)
        except Exception as error:
            rec.exception("profiling", name, error)
    checks: tuple[tuple[str, Callable[[], None]], ...] = (
        ("decision", lambda: decisions(artifacts, rec)),
        ("cleaning", lambda: execution(rec)),
        ("quality", lambda: thresholds(rec)),
        ("visualization", lambda: boundaries(rec)),
    )
    for component, call in checks:
        try:
            call()
        except Exception as error:
            rec.exception(component, "fixtures", error)
    for name, candidates in manifest("contracts")["chart_candidates"].items():
        if name in artifacts:
            actual = sorted(
                [
                    [c.chart_type.value, list(c.data_columns)]
                    for c in artifacts[name]["visualizations"].charts
                ]
            )
            rec.check(
                "visualization",
                name,
                "candidate_set",
                sorted(candidates),
                actual,
                metric="selection_accuracy",
            )
    metrics: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="dataforge-ai-evaluation-") as temp:
        directory = Path(temp)
        try:
            golden(directory / "golden", rec)
        except Exception as error:
            rec.exception("report", "golden", error)
        if performance:
            try:
                metrics["performance"] = measure(
                    directory / "performance",
                    manifest("contracts")["performance_rows"],
                    repetitions,
                )
            except Exception as error:
                rec.exception("performance", "benchmark", error)
    pairs = [
        (str(c.expected), str(c.actual))
        for c in rec.cases
        if c.component == "profiling" and c.case_id.endswith("/semantic_type")
    ]
    metrics["semantic_classification"] = classification(pairs)
    metrics["task_metrics"] = task_metrics(rec.cases)
    for component in sorted({c.component for c in rec.cases}):
        cases = [c for c in rec.cases if c.component == component]
        errors = [c.absolute_error for c in cases if c.absolute_error is not None]
        metrics[component] = {
            "case_pass_rate": sum(c.status == "pass" for c in cases) / len(cases),
            "case_count": len(cases),
            "max_absolute_error": max(errors, default=None),
        }
    # Keep performance measurements separate from component pass rates.
    metrics["acceptance_targets"] = manifest("contracts")["acceptance"]
    metrics["regression_matrix"] = {
        name: sorted({c.component for c in rec.cases if c.dataset == name}) for name in fixtures
    }
    counts: Counter[str] = Counter(c.status for c in rec.cases)
    warnings = list(LIMITATIONS)
    if not performance:
        warnings.append("Performance not run; use --performance for all three sizes.")
    return EvaluationRun(
        run_id=str(uuid4()),
        version=EVALUATION_VERSION,
        corpus_sha256=digest(),
        started_at=started,
        finished_at=datetime.now(UTC),
        environment={
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "pandas": version("pandas"),
            "numpy": version("numpy"),
            "seed": "none; deterministic literals/recipes",
        },
        datasets=list(fixtures),
        cases=rec.cases,
        metrics=metrics,
        failures=[c.case_id for c in rec.cases if c.status == "fail"],
        warnings=warnings,
        summary={
            "total": len(rec.cases),
            **{s: counts[s] for s in ("pass", "fail", "warning", "skip")},
        },
    )
