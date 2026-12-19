"""Test the evaluator itself, including mutations that must be detected."""

import json
from pathlib import Path
from typing import Any

import pytest

from backend.app.evaluation.assertions import ComponentFailure, Recorder, equivalent
from backend.app.evaluation.baselines import compare, save
from backend.app.evaluation.benchmarks import evaluate_domain, quality_truth, stage
from backend.app.evaluation.datasets import corpus, digest, manifest
from backend.app.evaluation.determinism import canonical
from backend.app.evaluation.metrics import classification, numbers, pearson, quantile
from backend.app.evaluation.models import EvaluationRun
from backend.app.evaluation.performance import measure
from backend.app.evaluation.reports import write
from backend.app.evaluation.runners import run
from backend.app.evaluation.settings import evaluation_settings
from backend.app.evaluation.summary import task_metrics


@pytest.fixture(scope="module")
def evaluated() -> EvaluationRun:
    return run(repetitions=2)


def test_all_contracts_and_required_components(evaluated: EvaluationRun) -> None:
    assert not evaluated.failures, [c for c in evaluated.cases if c.status == "fail"]
    required = {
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
        "ask_intent",
        "ask_execution",
        "ask_abstention",
        "security",
        "limits",
        "determinism",
    }
    assert required <= {c.component for c in evaluated.cases}
    assert len(evaluated.datasets) == 18
    ids = [c.case_id for c in evaluated.cases]
    assert len(ids) == len(set(ids))
    assert evaluated.metrics["task_metrics"]["unsafe_rejection"]["false_accept_count"] == 0


def test_report_roundtrip_and_json_finiteness(evaluated: EvaluationRun, tmp_path: Path) -> None:
    write(evaluated, tmp_path)
    restored = EvaluationRun.model_validate_json((tmp_path / "results.json").read_text())
    assert restored.model_dump(mode="json") == evaluated.model_dump(mode="json")
    json.dumps(restored.model_dump(mode="json"), allow_nan=False)
    text = (tmp_path / "report.md").read_text()
    assert "Executive summary" in text and "Warnings and limitations" in text
    assert evaluated.corpus_sha256 in text


@pytest.mark.parametrize(
    "expected,actual",
    [
        (True, 1),
        (False, 0),
        (1, 2),
        ([1, 2], [2, 1]),
        ({"a": 1}, {"a": 1, "b": 2}),
        (None, 0),
        (1.0, float("nan")),
        (1.0, float("inf")),
        ("1", 1),
        ([1], [1, 2]),
    ],
)
def test_comparator_detects_contract_mutations(expected: Any, actual: Any) -> None:
    assert not equivalent(expected, actual, 1e-9)


def test_numeric_tolerance_and_error_reporting() -> None:
    rec = Recorder()
    rec.check("eda", "fixture", "mean", 10.0, 10.0 + 1e-10, 1e-9)
    rec.check("ask_execution", "fixture", "mean", 10.0, 12.0, 1e-9)
    assert rec.cases[0].status == "pass"
    failed = rec.cases[1]
    assert failed.failure_class == "ask_execution_error"
    assert failed.absolute_error == 2 and failed.relative_error == 0.2


def test_ground_truth_corruption_is_detected() -> None:
    spec = corpus()["clean_numeric"]
    spec["row_count"] = 21
    spec["columns"]["income"]["semantic_type"] = "identifier"
    rec = Recorder()
    evaluate_domain("mutated", spec, rec)
    failed = {c.case_id for c in rec.cases if c.status == "fail"}
    assert "profiling/mutated/row_count" in failed
    assert "profiling/mutated/income/semantic_type" in failed


def test_analytical_regression_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.quality.engine import QualityEngine

    original = QualityEngine.evaluate

    def broken(self: QualityEngine, profile: Any) -> Any:
        return original(self, profile).model_copy(update={"overall_score": 0.0})

    monkeypatch.setattr(QualityEngine, "evaluate", broken)
    rec = Recorder()
    evaluate_domain("regression", corpus()["clean_numeric"], rec)
    assert any(c.case_id == "quality/regression/overall" and c.status == "fail" for c in rec.cases)


def test_exception_classification() -> None:
    def broken() -> None:
        raise ValueError("Synthetic failure")

    with pytest.raises(ComponentFailure) as error:
        stage("eda", broken)
    rec = Recorder()
    rec.exception("profiling", "fixture", error.value)
    assert rec.cases[0].failure_class == "eda_error"


def test_canonicalization_excludes_only_declared_paths() -> None:
    original = {"generated_at": "today", "dataset_id": "a", "nested": {"generated_at": "today"}}
    assert canonical(original, "report") == canonical(
        {**original, "generated_at": "tomorrow"}, "report"
    )
    assert canonical(original, "report") != canonical({**original, "dataset_id": "b"}, "report")
    assert canonical(original, "report") != canonical(
        {**original, "nested": {"generated_at": "tomorrow"}}, "report"
    )


def test_independent_oracles_hand_calculations() -> None:
    stats = numbers([1.0, 2.0, 3.0, 4.0])
    assert stats["mean"] == 2.5 and stats["q1"] == 1.75 and stats["q3"] == 3.25
    assert stats["std"] == pytest.approx((5 / 3) ** 0.5)
    assert stats["skewness"] == pytest.approx(0)
    assert quantile([], 0.5) is None
    assert pearson([1, 2, 3], [3, 2, 1]) == pytest.approx(-1)
    assert pearson([1, 1, 1], [1, 2, 3]) is None
    assert pearson([1, 2], [1, 2]) is None
    truth = quality_truth(corpus()["missingness"])
    assert truth["completeness"] == 61.8  # 191 missing cells / 500.


def test_metrics_do_not_hide_false_acceptance() -> None:
    rec = Recorder()
    rec.check("security", "ask_sales", "unsafe/no_execution", True, False)
    rec.check("decision", "fixture", "1/decision", "abstain", "apply")
    metrics = task_metrics(rec.cases)
    assert metrics["unsafe_rejection"]["false_accept_count"] == 1
    assert metrics["decisions"]["false_apply"] == 1
    assert metrics["ask_intent_exact"]["accuracy"] is None
    labels = classification([("numeric", "text"), ("numeric", "numeric")])
    assert labels["accuracy"] == 0.5 and labels["labels"]["numeric"]["recall"] == 0.5


def test_manifest_version_and_rationale() -> None:
    assert len(digest()) == 64
    for name in ("corpus", "contracts", "cleaning", "ask"):
        assert manifest(name)["evaluation_version"] == "1.1"
    assert all(c["rationale"] for spec in corpus().values() for c in spec["columns"].values())


def test_small_performance_measurement(tmp_path: Path) -> None:
    result = measure(tmp_path, [40], 2)["40"]
    assert result["profiling_peak_python_bytes"] > 0
    assert len(result["stages"]) == 10
    for stage_result in result["stages"].values():
        assert len(stage_result["samples_ms"]) == 2
        assert stage_result["p95_ms"] >= stage_result["median_ms"] >= 0


def test_baseline_is_compact_exclusive_and_failure_safe(
    evaluated: EvaluationRun, tmp_path: Path
) -> None:
    path = tmp_path / "baseline.json"
    save(evaluated, path)
    assert "cases" not in json.loads(path.read_text())
    assert compare(evaluated, path) == []
    with pytest.raises(FileExistsError):
        save(evaluated, path)
    failed = evaluated.model_copy(update={"failures": ["synthetic regression"]})
    with pytest.raises(ValueError):
        save(failed, tmp_path / "invalid.json")
    different = evaluated.model_copy(update={"corpus_sha256": "changed"})
    assert "not comparable" in compare(different, path)[0]


def test_timing_variance_is_advisory(evaluated: EvaluationRun, tmp_path: Path) -> None:
    before = evaluated.model_copy(deep=True)
    before.metrics["performance"] = {"1000": {"stages": {"profiling": {"median_ms": 10}}}}
    path = tmp_path / "baseline.json"
    save(before, path)
    after = before.model_copy(deep=True)
    after.metrics["performance"]["1000"]["stages"]["profiling"]["median_ms"] = 25
    assert "advisory" in compare(after, path)[0]
    assert after.failures == []


def test_nonfinite_regression_is_finite_reportable_failure() -> None:
    rec = Recorder()
    rec.check("eda", "fixture", "mean", 1.0, float("nan"), 1e-9)
    assert rec.cases[0].status == "fail"
    assert rec.cases[0].actual == {"nonfinite": "nan"}
    json.dumps(rec.cases[0].model_dump(mode="json"), allow_nan=False)


def test_evaluation_settings_ignore_developer_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ASK_MAX_ROWS", "1")
    monkeypatch.setenv("ASK_LLM_ENABLED", "true")
    monkeypatch.setenv("PROFILE_TOP_N", "1")
    settings = evaluation_settings(tmp_path)
    assert settings.ask_max_rows == 100000 and not settings.ask_llm_enabled
    assert settings.profile_top_n == 5 and settings.data_dir == tmp_path
