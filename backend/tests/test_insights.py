"""Grounding, limits, hostile overlays, aggregate privacy and snapshot preservation."""

import asyncio
import json
from collections import Counter
from typing import Any
from uuid import UUID

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pydantic import ValidationError

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import EDAOptions, EDAReport
from backend.app.insights.generator import InsightEngine
from backend.app.insights.models import InsightOptions, InsightType
from backend.app.insights.narrative import overlay
from backend.app.insights.validator import validate
from backend.app.profiling.models import DatasetProfile
from backend.app.quality.engine import QualityEngine
from backend.app.quality.models import DatasetQualityReport
from backend.app.visualization.service import VisualizationEngine


def rich_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "customer_id": list(range(20)),
            "amount": [float(i) for i in range(19)] + [1000.0],
            "profit": [float(i * 2) for i in range(19)] + [2000.0],
            "missing": [None] * 10 + [float(i) for i in range(10)],
            "category": ["private-category"] * 18 + ["other"] * 2,
            "date": pd.date_range("2025-01-01", periods=20),
            "notes": ["private row-level text " * 8] * 20,
        }
    )


def reports(
    frame: pd.DataFrame | None = None, options: EDAOptions | None = None
) -> tuple[EDAReport, DatasetProfile, DatasetQualityReport]:
    eda, profile = EDAEngine(options).analyze_with_profile(
        rich_frame() if frame is None else frame, dataset_id=UUID(int=123)
    )
    return eda, profile, QualityEngine().evaluate(profile)


def test_all_types_exact_evidence_and_immutable_snapshots() -> None:
    frame = rich_frame()
    before = frame.copy(deep=True)
    eda, profile, quality = reports(frame)
    charts = VisualizationEngine().generate(frame, eda)
    snapshots = [x.model_dump_json() for x in (eda, profile, quality, charts)]
    report = InsightEngine().generate(eda, profile, quality, charts)
    assert set(i.insight_type for i in report.insights) == set(InsightType)
    assert report == InsightEngine().generate(eda, profile, quality, charts)
    assert len({i.insight_id for i in report.insights}) == len(report.insights)
    assert any(i.visualization_ids for i in report.insights)
    assert {v for i in report.insights for v in i.visualization_ids} <= {
        c.chart_id for c in charts.charts
    }
    for item in report.insights:
        assert "private-category" not in item.model_dump_json()
        if item.insight_type == InsightType.CORRELATION:
            pair = next(
                p for p in eda.correlations.strong_pairs if (p.column_a, p.column_b) == item.columns
            )
            assert item.evidence["value"] == pair.correlation
        if item.insight_type == InsightType.QUALITY:
            dimension = next(
                d for d in quality.dimensions if d.dimension == item.evidence["dimension"]
            )
            assert item.evidence["value"] == dimension.score
        assert "customer_id" not in item.columns or item.insight_type == InsightType.CARDINALITY
    assert [x.model_dump_json() for x in (eda, profile, quality, charts)] == snapshots
    assert_frame_equal(frame, before)
    json.dumps(report.model_dump(mode="json"), allow_nan=False)


@pytest.mark.parametrize("missing,expected", [(0, False), (19, False), (20, True), (50, True)])
def test_missing_threshold(missing: int, expected: bool) -> None:
    frame = pd.DataFrame({"value": [None] * missing + [1.0] * (100 - missing)})
    result = InsightEngine().generate(*reports(frame))
    found = [i for i in result.insights if i.insight_type == InsightType.MISSINGNESS]
    assert bool(found) == expected
    if found:
        assert found[0].evidence["value"] == missing
        assert found[0].evidence["threshold"] == 20


@pytest.mark.parametrize(
    "count,threshold,expected",
    [(79, 80, False), (80, 80, True), (81, 80, True), (85, 90, False), (90, 90, True)],
)
def test_category_threshold(count: int, threshold: float, expected: bool) -> None:
    frame = pd.DataFrame({"group": ["a"] * count + ["b"] * (100 - count)})
    result = InsightEngine().generate(
        *reports(frame, EDAOptions(dominant_category_percentage=threshold))
    )
    assert any(i.insight_type == InsightType.CATEGORICAL for i in result.insights) == expected


@pytest.mark.parametrize(
    "values,shape",
    [
        ([1.0, 1.0, 1.0], "constant"),
        ([1.0, 2.0, 3.0], "approximately_symmetric"),
        ([1.0, 2.0, 100.0], "right_skewed"),
        ([-100.0, -2.0, -1.0], "left_skewed"),
        ([1.0], "insufficient_data"),
    ],
)
def test_shapes(values: list[float], shape: str) -> None:
    result = InsightEngine().generate(*reports(pd.DataFrame({"measure": values})))
    item = next(i for i in result.insights if i.insight_type == InsightType.DISTRIBUTION)
    assert item.evidence["value"] == shape


@pytest.mark.parametrize("limit", [0, 1, 3, 30])
def test_total_limits(limit: int) -> None:
    evidence = reports()
    full = InsightEngine().generate(*evidence)
    limited = InsightEngine(InsightOptions(max_total=limit)).generate(*evidence)
    assert limited.generated_insight_count == min(limit, len(full.insights))
    assert limited.omitted_insight_count == len(full.insights) - len(limited.insights)
    assert sum(limited.omitted_by_type.values()) == limited.omitted_insight_count


@pytest.mark.parametrize("kind", list(InsightType))
def test_family_limits(kind: InsightType) -> None:
    field = "max_" + ("quality" if kind == InsightType.QUALITY else kind.value)
    options = InsightOptions.model_validate({field: 0})
    result = InsightEngine(options).generate(*reports())
    assert not any(i.insight_type == kind for i in result.insights)
    assert result.omitted_by_type[kind] > 0


@pytest.mark.parametrize(
    "claim",
    [
        "X causes Y",
        "X drives Y",
        "X leads to Y",
        "X impacts Y",
        "Statistically significant",
        "Normally distributed",
        "Sales will increase",
        "Delete outliers",
        "Users refused to answer",
        "The company performs well",
        "Correlation is 0.12345",
    ],
)
def test_unsupported_claim_rejected(claim: str) -> None:
    original = InsightEngine().generate(*reports()).insights[0]
    with pytest.raises(ValueError):
        validate(original.model_copy(update={"summary": claim}), original, set(original.columns))


@pytest.mark.parametrize(
    "mutation",
    [
        {"columns": ("invented",)},
        {"evidence": {"metric": "invented", "value": 1}},
        {"evidence": {"value": float("nan")}},
        {"evidence": {"value": float("inf")}},
        {"evidence": {"threshold": -1}},
        {"insight_type": "invented"},
        {"visualization_ids": ("nonexistent",)},
        {"evidence": {"metric": "missing_percentage", "value": 99}},
    ],
)
def test_tampered_evidence_rejected(mutation: dict[str, Any]) -> None:
    original = InsightEngine().generate(*reports()).insights[0]
    with pytest.raises(ValueError):
        validate(original.model_copy(update=mutation), original, set(original.columns))


class MockProvider:
    def __init__(self, mode: str = "success") -> None:
        self.mode = mode
        self.calls: list[dict[str, Any]] = []

    async def generate(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        if self.mode == "timeout":
            await asyncio.sleep(1)
        if self.mode == "unavailable":
            raise RuntimeError("provider-secret /private/path")
        if self.mode == "malformed":
            return "not json"
        if self.mode == "schema":
            return '{"raw":"provider-secret"}'
        if self.mode == "oversize":
            return "x" * 100000
        evidence = json.loads(kwargs["payload"])["evidence"]
        items = [
            {
                "insight_id": item["insight_id"],
                **{field: choices[1] for field, choices in item["approved_choices"].items()},
            }
            for item in evidence
        ]
        if self.mode == "claim":
            items[0]["summary"] = "X causes Y and predicts tomorrow."
        if self.mode == "identity":
            items[0]["insight_id"] = "invented"
        if self.mode == "extra":
            items[0]["severity"] = "important"
        return json.dumps({"narratives": items})


@pytest.mark.parametrize(
    "mode,warning",
    [
        ("success", None),
        ("timeout", "llm_timeout"),
        ("unavailable", "llm_unavailable"),
        ("malformed", "llm_validation_failed"),
        ("schema", "llm_validation_failed"),
        ("oversize", "llm_validation_failed"),
        ("claim", "llm_validation_failed"),
        ("identity", "llm_validation_failed"),
        ("extra", "llm_validation_failed"),
    ],
)
def test_provider_overlay(mode: str, warning: str | None) -> None:
    frame = rich_frame().rename(columns={"amount": "secret-header /private/path"})
    report = InsightEngine(
        InsightOptions(llm_enabled=True, llm_timeout_seconds=0.01, llm_max_evidence_items=3)
    ).generate(*reports(frame))
    provider = MockProvider(mode)
    result = asyncio.run(overlay(report, provider))
    assert len(provider.calls) == 1
    payload = provider.calls[0]["payload"]
    assert len(json.loads(payload)["evidence"]) == 3
    for secret in (
        "private-category",
        "private row-level text",
        "secret-header",
        "/private/path",
        "customer_id",
        "storage_path",
        "DataFrame",
        "api_key",
    ):
        assert secret not in payload
    assert "provider-secret" not in result.model_dump_json()
    if warning:
        assert result.warnings == (warning,)
        assert result.insights == report.insights
    else:
        assert sum(i.llm_generated for i in result.insights) == 3
        assert result.generation_metadata.llm_deferred_count == len(report.insights) - 3
        for new, old in zip(result.insights, report.insights, strict=True):
            assert new.evidence == old.evidence
            assert new.columns == old.columns


def test_disabled_unconfigured_empty_and_zero_payload() -> None:
    provider = MockProvider()
    report = InsightEngine().generate(*reports())
    assert asyncio.run(overlay(report, provider)) == report
    assert not provider.calls
    options = InsightOptions(llm_enabled=True)
    report = InsightEngine(options).generate(*reports())
    assert asyncio.run(overlay(report, None)).warnings == ("llm_unavailable",)
    report = InsightEngine(InsightOptions(llm_enabled=True, llm_max_evidence_items=0)).generate(
        *reports()
    )
    assert asyncio.run(overlay(report, provider)).generation_metadata.llm_status == "no_evidence"
    assert not provider.calls


@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame({"empty": pd.Series(dtype=object)}),
        pd.DataFrame({"text": ["a long confidential narrative " * 10] * 5}),
        pd.DataFrame({"missing": [None] * 5}),
        pd.DataFrame({"huge": [10**400] * 3}, dtype=object),
    ],
)
def test_unsuitable_data(frame: pd.DataFrame) -> None:
    report = InsightEngine().generate(*reports(frame))
    json.dumps(report.model_dump(mode="json"), allow_nan=False)
    assert not any(i.insight_type == InsightType.CORRELATION for i in report.insights)


def test_snapshot_mismatch_and_configuration() -> None:
    eda, profile, quality = reports()
    with pytest.raises(ValueError):
        InsightEngine().generate(eda.model_copy(update={"row_count": 999}), profile, quality)
    charts = VisualizationEngine().generate(rich_frame(), eda)
    with pytest.raises(ValueError):
        InsightEngine().generate(
            eda, profile, quality, charts.model_copy(update={"dataset_id": None})
        )
    with pytest.raises(ValidationError):
        InsightOptions(max_total=101)


def test_wide_bounded_and_correlation_threshold() -> None:
    frame = pd.DataFrame({f"measure_{i}": [float(j) for j in range(10)] for i in range(40)})
    result = InsightEngine().generate(*reports(frame, EDAOptions(strong_correlation_threshold=1)))
    assert len(result.insights) <= 30
    assert Counter(i.insight_type for i in result.insights)[InsightType.CORRELATION] == 10
    assert result.omitted_insight_count > 0
    assert max(Counter(i.insight_type for i in result.insights).values()) <= 10


def test_exact_outlier_temporal_cardinality_and_missing_evidence() -> None:
    eda, profile, quality = reports()
    result = InsightEngine().generate(eda, profile, quality)
    for item in result.insights:
        if item.insight_type == InsightType.OUTLIER:
            stats = next(
                n.statistics.outliers
                for n in eda.numeric_analysis
                if n.column_name == item.columns[0]
            )
            assert stats is not None
            assert item.evidence["value"] == stats.count
            assert item.evidence["lower_fence"] == stats.lower_fence
            assert item.evidence["upper_fence"] == stats.upper_fence
        elif item.insight_type == InsightType.TEMPORAL:
            dates = eda.datetime_analysis[0].statistics
            assert item.evidence["value"] == dates.date_range_seconds
            assert item.evidence["minimum_datetime"] == dates.minimum_datetime
            assert item.evidence["maximum_datetime"] == dates.maximum_datetime
        elif item.insight_type == InsightType.CARDINALITY:
            column = next(c for c in profile.columns if c.column_name == item.columns[0])
            assert item.evidence["value"] == column.unique_percentage
            assert item.evidence["semantic_type"] == column.semantic_type


def test_correlation_boundary_and_exclusions() -> None:
    frame = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0, 4.0, 5.0],
            "b": [2.0, 3.0, 5.0, 4.0, 8.0],
            "customer_id": [1.0, 2.0, 3.0, 4.0, 5.0],
            "constant": [1.0] * 5,
        }
    )
    eda, _, _ = reports(frame)
    r = abs(eda.correlations.strong_pairs[0].correlation)
    for threshold, expected in [(r, True), (min(1.0, r + 0.01), False)]:
        result = InsightEngine().generate(
            *reports(frame, EDAOptions(strong_correlation_threshold=threshold))
        )
        relationships = [i for i in result.insights if i.insight_type == InsightType.CORRELATION]
        assert bool(relationships) == expected
        for item in relationships:
            assert item.evidence["threshold"] == threshold
            assert "customer_id" not in item.columns and "constant" not in item.columns


def test_high_cardinality_and_candidate_dates() -> None:
    frame = pd.DataFrame(
        {
            "label": [f"value_{i}" for i in range(30)],
            "date": [f"2025-01-{i + 1:02d}" for i in range(30)],
        }
    )
    result = InsightEngine().generate(*reports(frame))
    assert any(i.insight_type == InsightType.CARDINALITY for i in result.insights)
    assert not any(i.insight_type == InsightType.TEMPORAL for i in result.insights)
    assert all("value_0" not in i.model_dump_json() for i in result.insights)


def test_payload_byte_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.insights import narrative

    monkeypatch.setattr(narrative, "MAX_PAYLOAD_BYTES", 1)
    provider = MockProvider()
    report = InsightEngine(InsightOptions(llm_enabled=True)).generate(*reports())
    result = asyncio.run(overlay(report, provider))
    assert result.warnings == ("llm_validation_failed",)
    assert result.insights == report.insights
    assert not provider.calls
