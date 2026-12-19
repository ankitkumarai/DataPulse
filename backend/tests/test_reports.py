"""Exact artifact composition, cross-artifact validation and finite private JSON."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch
from uuid import UUID

import numpy as np
import pandas as pd
import pytest

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource
from backend.app.cleaning.models import CleaningPlan as ExecutionPlan
from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.decision.engine import CleaningDecisionEngine
from backend.app.insights.generator import InsightEngine
from backend.app.insights.models import InsightOptions
from backend.app.insights.narrative import overlay
from backend.app.profiling.models import DatasetProfile
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.reports.composer import ReportComposer
from backend.app.reports.errors import ReportError, ReportSerializationError
from backend.app.reports.models import ReportOptions
from backend.app.reports.serializer import check_json, content_json, safe_dump
from backend.app.reports.validator import validate_report
from backend.app.visualization.models import VisualizationOptions
from backend.app.visualization.service import VisualizationEngine
from backend.tests.test_insights import MockProvider, reports, rich_frame


def artifacts(frame: pd.DataFrame | None = None) -> tuple[DatasetProfile, dict[str, Any]]:
    frame = rich_frame() if frame is None else frame
    eda, profile, quality = reports(frame)
    plan = CleaningDecisionEngine().evaluate(profile, quality)
    charts = VisualizationEngine().generate(frame, eda)
    insights = InsightEngine().generate(eda, profile, quality, charts)
    return profile, {
        "source": eda.source,
        "quality": quality,
        "plan": plan,
        "eda": eda,
        "visualizations": charts,
        "insights": insights,
    }


def test_complete_exact_composition_without_engines() -> None:
    profile, inputs = artifacts()
    snapshots = {key: value.model_dump_json() for key, value in inputs.items() if key != "source"}
    profile_before = profile.model_dump_json()
    with (
        patch.object(DatasetProfiler, "profile", side_effect=AssertionError("No scan")),
        patch.object(EDAEngine, "analyze", side_effect=AssertionError("No analysis")),
        patch.object(VisualizationEngine, "generate", side_effect=AssertionError("No charts")),
        patch.object(InsightEngine, "generate", side_effect=AssertionError("No insights")),
    ):
        report = ReportComposer().compose(profile, **inputs)
        later = ReportComposer().compose(
            profile, **inputs, generated_at=report.generated_at + timedelta(days=1)
        )
    assert content_json(report) == content_json(later)
    assert report.report_id == later.report_id
    assert report.generated_at != later.generated_at
    for field in ("quality", "eda", "visualizations", "insights"):
        assert getattr(report, field) == inputs[field]
        assert getattr(report, field) is not inputs[field]
    assert report.cleaning.proposed_plan == inputs["plan"]
    assert report.cleaning.proposed_action_count == len(inputs["plan"].actions)
    assert report.cleaning.execution_status == "not_available"
    assert report.cleaning.execution_result is None
    assert report.dataset.row_count == profile.row_count
    assert report.dataset.duplicate_row_percentage == profile.duplicate_row_percentage
    for projected, original in zip(report.schema_profile.columns, profile.columns, strict=True):
        for field, value in projected.model_dump().items():
            assert getattr(original, field) == value
    assert {
        key: value.model_dump_json() for key, value in inputs.items() if key != "source"
    } == snapshots
    assert profile.model_dump_json() == profile_before
    assert json.loads(safe_dump(report))["report_version"] == "1.0"
    assert len(report.limitations) == 6
    validate_report(report)


@pytest.mark.parametrize("section", ["quality", "plan", "eda", "visualizations", "insights"])
def test_missing_artifact(section: str) -> None:
    profile, inputs = artifacts()
    inputs[section] = None
    # Existing insight chart links cannot point at an unavailable artifact.
    if section == "visualizations":
        inputs["insights"] = InsightEngine().generate(inputs["eda"], profile, inputs["quality"])
    report = ReportComposer().compose(profile, **inputs)
    key = "cleaning_plan" if section == "plan" else section
    state = next(s for s in report.metadata.availability if s.section == key)
    assert state.status == "not_available"
    assert state.reason == "artifact_not_supplied"


@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame(),
        pd.DataFrame({"value": [None] * 3}),
        pd.DataFrame({"value": [1.0] * 3}),
        pd.DataFrame({"notes": ["confidential text " * 20] * 3}),
    ],
)
def test_empty_degenerate_and_private_text(frame: pd.DataFrame) -> None:
    profile, inputs = artifacts(frame)
    report = ReportComposer().compose(profile, **inputs)
    assert "confidential text" not in safe_dump(report)
    assert report.dataset.row_count == len(frame)
    validate_report(report)


def test_empty_charts_and_insights() -> None:
    profile, inputs = artifacts()
    inputs["visualizations"] = VisualizationEngine(
        VisualizationOptions(max_total_charts=0)
    ).generate(rich_frame(), inputs["eda"])
    inputs["insights"] = InsightEngine(InsightOptions(max_total=0)).generate(
        inputs["eda"], profile, inputs["quality"]
    )
    report = ReportComposer().compose(profile, **inputs)
    assert all(
        s.status == "empty"
        for s in report.metadata.availability
        if s.section in {"visualizations", "insights"}
    )
    assert "0 charts and 0 insights" in report.summary


@pytest.mark.parametrize("limit", [0, 1, 3, 100])
def test_bounded_schema_warnings(limit: int) -> None:
    profile, inputs = artifacts()
    report = ReportComposer(ReportOptions(max_schema_columns=limit, max_warnings=limit)).compose(
        profile, **inputs
    )
    assert len(report.schema_profile.columns) <= limit
    assert report.schema_profile.omitted_column_count == profile.column_count - len(
        report.schema_profile.columns
    )
    assert len(report.warnings) <= limit
    assert len({(w.category, w.source, w.code, w.message) for w in report.warnings}) == len(
        report.warnings
    )
    if limit < 3:
        assert report.metadata.omitted_warning_count > 0


@pytest.mark.parametrize("mode", ["success", "unavailable", "claim"])
def test_narrative_preserved_no_regeneration(mode: str) -> None:
    profile, inputs = artifacts()
    deterministic = InsightEngine(
        InsightOptions(llm_enabled=True, llm_max_evidence_items=2)
    ).generate(inputs["eda"], profile, inputs["quality"], inputs["visualizations"])
    provider = MockProvider(mode)
    inputs["insights"] = asyncio.run(overlay(deterministic, provider))
    report = ReportComposer().compose(profile, **inputs)
    assert report.insights == inputs["insights"]
    assert len(provider.calls) == 1
    assert any(w.category == "llm_unavailable" for w in report.warnings) == (mode != "success")


@pytest.mark.parametrize(
    "section,update",
    [
        ("quality", {"dataset_id": UUID(int=99)}),
        ("quality", {"total_issues": 999}),
        ("quality", {"assessed_dimension_count": 999}),
        ("quality", {"overall_score": float("nan")}),
        ("plan", {"dataset_id": UUID(int=99)}),
        ("eda", {"row_count": 999}),
        ("eda", {"column_count": 999}),
        ("eda", {"source": DataSource.CLEANED}),
        ("visualizations", {"generated_chart_count": 999}),
        ("visualizations", {"omitted_details_truncated": 999}),
        ("insights", {"generated_insight_count": 999}),
        ("insights", {"omitted_insight_count": 999}),
    ],
)
def test_invalid_artifacts_fail(section: str, update: dict[str, Any]) -> None:
    profile, inputs = artifacts()
    inputs[section] = inputs[section].model_copy(update=update)
    with pytest.raises(ReportError):
        ReportComposer().compose(profile, **inputs)


def test_bad_chart_links_duplicate_insights_and_charts() -> None:
    profile, inputs = artifacts()
    insights = inputs["insights"]
    first = insights.insights[0]
    inputs["insights"] = insights.model_copy(
        update={
            "insights": (first.model_copy(update={"visualization_ids": ("missing",)}),)
            + insights.insights[1:]
        }
    )
    with pytest.raises(ReportError):
        ReportComposer().compose(profile, **inputs)
    inputs["insights"] = insights.model_copy(
        update={"insights": (first, first), "generated_insight_count": 2}
    )
    with pytest.raises(ReportError):
        ReportComposer().compose(profile, **inputs)
    inputs["insights"] = None
    charts = inputs["visualizations"]
    inputs["visualizations"] = charts.model_copy(
        update={"charts": (charts.charts[0],) * 2, "generated_chart_count": 2}
    )
    with pytest.raises(ReportError):
        ReportComposer().compose(profile, **inputs)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        np.int64(1),
        pd.DataFrame(),
        pd.Series([1]),
        pd.Timestamp("2025-01-01"),
        pd.Timedelta(days=1),
        {"storage_path": "C:/private"},
        {"nested": {"API_KEY": "secret"}},
        object(),
    ],
)
def test_unsafe_json_rejected(value: object) -> None:
    with pytest.raises(ReportSerializationError):
        check_json(value)


@pytest.mark.parametrize(
    "update",
    [
        {"report_id": "fake"},
        {"report_version": "2.0"},
        {"dataset_id": UUID(int=99)},
        {"summary": "Unsupported business claim"},
        {"generated_at": datetime(2025, 1, 1)},
        {"limitations": ()},
        {"warnings": ()},
    ],
)
def test_final_report_tampering(update: dict[str, Any]) -> None:
    profile, inputs = artifacts()
    report = ReportComposer().compose(profile, **inputs)
    with pytest.raises(ReportError):
        validate_report(report.model_copy(update=update))


def test_input_profile_invalid_and_execution_distinction() -> None:
    profile, inputs = artifacts()
    with pytest.raises(ReportError):
        ReportComposer().compose(profile.model_copy(update={"column_count": 999}), **inputs)
    plan = ExecutionPlan.model_validate(
        {
            "operations": [
                {
                    "operation_type": "impute_numeric",
                    "column_name": "missing",
                    "operation_id": "explicit",
                    "reason": "Explicit test request",
                }
            ]
        }
    )
    output = CleaningPipeline().run(rich_frame(), plan, dataset_id=profile.dataset_id)
    before = output.metadata.model_dump_json()
    original_report = ReportComposer().compose(profile, **inputs, execution=output.metadata)
    assert original_report.cleaning.executed_action_count == 1
    assert original_report.cleaning.execution_result == output.metadata
    assert original_report.cleaning.proposed_plan == inputs["plan"]
    cleaned_profile, cleaned_inputs = artifacts(output.cleaned_dataframe)
    cleaned_inputs["source"] = DataSource.CLEANED
    for field in ("eda", "visualizations", "insights"):
        cleaned_inputs[field] = cleaned_inputs[field].model_copy(
            update={"source": DataSource.CLEANED}
        )
    cleaned_inputs["plan"] = inputs["plan"]
    cleaned_report = ReportComposer().compose(
        cleaned_profile,
        **cleaned_inputs,
        plan_source=DataSource.SUPPLIED,
        execution=output.metadata,
    )
    assert cleaned_report.cleaning.proposed_plan_source == DataSource.SUPPLIED
    assert output.metadata.model_dump_json() == before
    with pytest.raises(ReportError):
        ReportComposer().compose(
            profile,
            **inputs,
            execution=output.metadata.model_copy(update={"operations_applied": 999}),
        )


def test_safe_allowlisted_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "DO_NOT_EXPOSE")
    monkeypatch.setenv("DATABASE_URL", "private://internal")
    profile, inputs = artifacts()
    report = ReportComposer().compose(
        profile, **inputs, generated_at=datetime(2025, 1, 1, tzinfo=UTC)
    )
    rendered = safe_dump(report)
    for sensitive in (
        "DO_NOT_EXPOSE",
        "private://internal",
        "storage_path",
        "original_filename",
        "private row-level text",
        "C:\\Users",
    ):
        assert sensitive not in rendered
    assert set(report.metadata.configuration) == {"profile", "eda", "visualizations", "insights"}
    # A malformed extension cannot smuggle a credential into a Plotly dictionary.
    charts = inputs["visualizations"]
    first = charts.charts[0].model_copy(update={"plotly_spec": {"api_key": "secret"}})
    inputs["visualizations"] = charts.model_copy(update={"charts": (first,) + charts.charts[1:]})
    with pytest.raises(ReportError):
        ReportComposer().compose(profile, **inputs)


def test_profile_only_and_metadata_validation() -> None:
    profile, _ = artifacts()
    report = ReportComposer().compose(profile, source=DataSource.SUPPLIED)
    assert report.metadata.generated_from == ("profile",)
    assert report.eda is None
    assert report.quality is None
    assert report.insights is None
    assert report.visualizations is None
    assert report.warnings
    full_profile, inputs = artifacts()
    full = ReportComposer().compose(full_profile, **inputs)
    for update in (
        {"configuration": {"profile": {}, "secret_setting": "hidden"}},
        {"engine_versions": {"profile": "fake"}},
        {"section_order": ("wrong",)},
        {"omitted_warning_count": 999},
        {"availability": ()},
    ):
        invalid = full.model_copy(update={"metadata": full.metadata.model_copy(update=update)})
        with pytest.raises(ReportError):
            validate_report(invalid, verify_identity=False)


def test_composition_copies_mutable_artifacts() -> None:
    profile, inputs = artifacts()
    report = ReportComposer().compose(profile, **inputs)
    assert report.visualizations is not None and report.insights is not None
    original_charts = inputs["visualizations"].model_dump_json()
    original_insights = inputs["insights"].model_dump_json()
    report.visualizations.charts[0].plotly_spec.clear()
    report.insights.insights[0].evidence.clear()
    assert inputs["visualizations"].model_dump_json() == original_charts
    assert inputs["insights"].model_dump_json() == original_insights
