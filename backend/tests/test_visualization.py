"""Chart selection, bounded rendering, security, and reproducibility."""

import json
import math

import pandas as pd
import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from pandas.testing import assert_frame_equal
from pydantic import ValidationError

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import EDAOptions, EDAReport
from backend.app.core.config import Settings
from backend.app.visualization.errors import VisualizationError, VisualizationSerializationError
from backend.app.visualization.models import (
    ChartSpec,
    ChartType,
    IntelligenceOptions,
    VisualizationOptions,
    VisualizationReport,
)
from backend.app.visualization.serialization import plotly_json
from backend.app.visualization.service import VisualizationEngine


def report(
    frame: pd.DataFrame, options: VisualizationOptions | None = None, eda: EDAReport | None = None
) -> VisualizationReport:
    snapshot = frame.copy(deep=True)
    selected = options or VisualizationOptions()
    eda = eda or EDAEngine(
        EDAOptions(strong_correlation_threshold=selected.strong_correlation_threshold)
    ).analyze(frame)
    before = eda.model_dump_json()
    engine = VisualizationEngine(selected)
    result = engine.generate(frame, eda)
    assert result.model_dump_json() == engine.generate(frame, eda).model_dump_json()
    assert_frame_equal(frame, snapshot, check_exact=True)
    assert eda.model_dump_json() == before
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    assert len(result.charts) <= selected.max_total_charts
    assert len({chart.chart_id for chart in result.charts}) == len(result.charts)
    for chart in result.charts:
        assert chart.reason and chart.evidence
        go.Figure(chart.plotly_spec)  # Every returned spec must pass Plotly's schema validation.
    return result


def charts(result: VisualizationReport, kind: ChartType) -> list[ChartSpec]:
    return [chart for chart in result.charts if chart.chart_type == kind]


def trace(chart: ChartSpec) -> dict[str, object]:
    # Parse through JSON to inspect exactly what the frontend receives.
    return json.loads(chart.model_dump_json())["plotly_spec"]["data"][0]  # type: ignore[no-any-return]


@pytest.mark.parametrize("dtype", ["float64", "Float64", "Int64", "object"])
def test_histogram_box_and_finite_values(dtype: str) -> None:
    frame = pd.DataFrame({"amount": pd.Series([-3, -1, 0, 1, 5, None], dtype=dtype)})
    result = report(frame)
    histogram = charts(result, ChartType.HISTOGRAM)[0]
    box = charts(result, ChartType.BOX)[0]
    assert box.x_column is None and box.y_column == "amount"
    data = trace(histogram)
    counts = data["y"]
    assert isinstance(counts, list)
    assert sum(counts) == 5
    assert histogram.evidence["bin_count"] == 5
    assert histogram.evidence["excluded_rows"] == 1
    assert not histogram.sampling.sampling_applied
    assert trace(box)["lowerfence"] == [-3]
    assert trace(box)["upperfence"] == [5]
    assert "min/max" in box.warnings[0]


@pytest.mark.parametrize("values", [[], [1], [1, 2], [1, 1, 1], [math.inf, -math.inf, None]])
def test_tiny_constant_and_nonfinite_exclusions(values: list[float | None]) -> None:
    result = report(pd.DataFrame({"amount": pd.Series(values, dtype=float)}))
    assert not charts(result, ChartType.HISTOGRAM)
    assert not charts(result, ChartType.BOX)
    assert result.omitted_chart_count == 2


def test_nonfinite_extreme_ranges_and_missingness_policy() -> None:
    result = report(pd.DataFrame({"amount": [-1e308, 0, 1e308, math.inf, None]}))
    hist = charts(result, ChartType.HISTOGRAM)[0]
    assert hist.evidence["finite_count"] == 3 and hist.evidence["excluded_rows"] == 2
    very_missing = report(pd.DataFrame({"a": [1.0, 2, 3] + [None] * 20}))
    assert not charts(very_missing, ChartType.HISTOGRAM)
    assert any(item.reason == "overwhelming_missingness" for item in very_missing.omitted_charts)
    huge = report(pd.DataFrame({"a": pd.Series([10**400, 2, 3], dtype=object)}))
    assert any(item.reason == "nonfinite_data" for item in huge.omitted_charts)


@pytest.mark.parametrize("name", ["customer_id", "order_id", "transaction_id"])
def test_identifier_protection_including_missingness(name: str) -> None:
    result = report(pd.DataFrame({name: [1, 2, None, 4]}))
    assert not result.charts
    assert result.omitted_charts[0].reason == "identifier_excluded"


def test_category_topn_ties_and_colliding_truncated_labels() -> None:
    a, b = "x" * 65 + "a", "x" * 65 + "b"
    frame = pd.DataFrame({"region": pd.Series([a, b, "third", None] * 5, dtype="category")})
    result = report(frame, VisualizationOptions(top_n_categories=2))
    chart = charts(result, ChartType.BAR)[0]
    data = trace(chart)
    assert data["x"] == ["category-0", "category-1"]
    assert data["y"] == [5, 5]
    assert chart.evidence["omitted_observations"] == 5
    assert any("collide" in warning for warning in chart.warnings)
    assert any("truncated" in warning for warning in chart.warnings)
    assert a not in chart.model_dump_json() and b not in chart.model_dump_json()


@pytest.mark.parametrize(
    "values", [["a", "a", "a"], ["a", "b", "c"], [str(i) for i in range(30)] * 4]
)
def test_categorical_unsuitable(values: list[str]) -> None:
    result = report(pd.DataFrame({"region": pd.Series(values, dtype="category")}))
    assert not charts(result, ChartType.BAR)
    assert result.omitted_charts


def test_scatter_uses_eda_and_deterministic_sample() -> None:
    frame = pd.DataFrame(
        {"a": [float(i) for i in range(101)], "b": [float(-i) for i in range(101)]}
    )
    result = report(frame, VisualizationOptions(max_scatter_points=5))
    scatter = charts(result, ChartType.SCATTER)[0]
    assert trace(scatter)["x"] == [0.0, 25.0, 50.0, 75.0, 100.0]
    assert scatter.sampling.population_size == 101 and scatter.sampling.sample_size == 5
    assert scatter.sampling.sampling_applied
    assert scatter.evidence["correlation"] == pytest.approx(-1)
    eda = EDAEngine().analyze(frame)
    no_pairs = eda.model_copy(
        update={"correlations": eda.correlations.model_copy(update={"strong_pairs": ()})}
    )
    assert not charts(report(frame, eda=no_pairs), ChartType.SCATTER)
    pair = eda.correlations.strong_pairs[0]
    duplicated = eda.model_copy(
        update={
            "correlations": eda.correlations.model_copy(
                update={
                    "strong_pairs": (
                        pair,
                        pair.model_copy(
                            update={"column_a": pair.column_b, "column_b": pair.column_a}
                        ),
                    )
                }
            )
        }
    )
    assert len(charts(report(frame, eda=duplicated), ChartType.SCATTER)) == 1


def test_scatter_threshold_pair_count_and_nonfinite() -> None:
    frame = pd.DataFrame({"a": [0.0, 1, 2, 3, math.inf], "b": [0.0, 1, 3, 2, 4]})
    eda = EDAEngine(EDAOptions(strong_correlation_threshold=0.1)).analyze(frame)
    assert charts(
        report(frame, VisualizationOptions(strong_correlation_threshold=0.7), eda),
        ChartType.SCATTER,
    )
    assert not charts(
        report(frame, VisualizationOptions(strong_correlation_threshold=0.95), eda),
        ChartType.SCATTER,
    )
    pair = eda.correlations.strong_pairs[0].model_copy(update={"pair_count": 2})
    insufficient = eda.model_copy(
        update={"correlations": eda.correlations.model_copy(update={"strong_pairs": (pair,)})}
    )
    assert not charts(report(frame, eda=insufficient), ChartType.SCATTER)


def test_datetime_sorted_duplicates_missing_and_sampling() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(
                pd.Series(["2025-01-03", "2025-01-01", "2025-01-01", None, "2025-01-02"])
            ),
            "amount": [3.0, 1, 2, 99, 4],
        }
    )
    result = report(frame, VisualizationOptions(max_line_points=3))
    line = charts(result, ChartType.LINE)[0]
    assert trace(line)["y"] == [1.0, 2.0, 3.0]
    assert line.evidence["duplicate_timestamp_count"] == 1
    assert line.sampling.population_size == 4
    assert line.sampling.sampling_applied
    assert line.aggregation is None
    assert trace(line)["x"] == ["2025-01-01T00:00:00", "2025-01-01T00:00:00", "2025-01-03T00:00:00"]


def test_datetime_without_measure_constant_and_candidate_text() -> None:
    frame = pd.DataFrame({"date": pd.date_range("2025-01-01", periods=5)})
    assert report(frame).omitted_charts[0].reason == "no_suitable_measure"
    frame["a"] = 1.0
    assert not charts(report(frame), ChartType.LINE)
    frame["a"] = range(5)
    frame["date"] = pd.Timestamp("2025-01-01")
    assert not charts(report(frame), ChartType.LINE)
    assert not charts(report(pd.DataFrame({"date": ["2025-01-01", "2025-01-02"]})), ChartType.LINE)


def test_missingness_sorting_and_limits() -> None:
    frame = pd.DataFrame({"b": [1.0, None, None], "a": [None, 1.0, None], "c": [1.0, 2.0, None]})
    missing = charts(
        report(frame, VisualizationOptions(max_missingness_columns=2)), ChartType.MISSINGNESS
    )[0]
    assert missing.data_columns == ("a", "b")
    assert trace(missing)["y"] == [2, 2]
    assert missing.warnings
    assert not charts(report(pd.DataFrame({"a": [1.0, 2, 3]})), ChartType.MISSINGNESS)


def test_total_and_family_limits() -> None:
    frame = pd.DataFrame({f"amount{i}": [float(j * (i + 1)) for j in range(20)] for i in range(8)})
    for i in range(3):
        frame[f"date{i}"] = pd.date_range("2025-01-01", periods=20)
        frame[f"region{i}"] = ["north", "south"] * 10
    options = VisualizationOptions(
        max_total_charts=8,
        max_numeric_distribution_charts=2,
        max_categorical_charts=1,
        max_scatter_charts=2,
        max_datetime_charts=2,
        max_numeric_measures_per_datetime=1,
        max_omitted_charts=3,
        # Keep this legacy family-budget regression isolated from the new families.
        intelligence=IntelligenceOptions(
            max_composition_charts=0,
            max_aggregate_charts=0,
            enable_area=False,
            enable_heatmap=False,
        ),
    )
    result = report(frame, options)
    assert len(charts(result, ChartType.HISTOGRAM)) + len(charts(result, ChartType.BOX)) == 2
    assert len(charts(result, ChartType.BAR)) == 1
    assert len(charts(result, ChartType.SCATTER)) == 2
    assert len(charts(result, ChartType.LINE)) == 2
    assert len(result.omitted_charts) == 3 and result.omitted_details_truncated > 0
    assert report(frame, VisualizationOptions(max_total_charts=1)).generated_chart_count == 1
    assert report(frame, VisualizationOptions(max_total_charts=0)).generated_chart_count == 0


def test_untrusted_labels_are_inert_and_text_is_not_exposed() -> None:
    name = '<script>alert("x")</script>'
    category = '<a href="javascript:alert(1)">x</a>'
    frame = pd.DataFrame(
        {
            name: [1.0, 2, 3, 4],
            "region": [category, "other"] * 2,
            "notes": ["private token = ABC123"] * 4,
        }
    )
    result = report(frame)
    assert "private token" not in result.model_dump_json()
    for chart in result.charts:
        assert "<script>" not in json.dumps(chart.plotly_spec)
        assert "<a href=" not in json.dumps(chart.plotly_spec)
    assert "&lt;" in charts(result, ChartType.HISTOGRAM)[0].title


def test_invalid_serialization_and_mismatched_input() -> None:
    with pytest.raises(VisualizationSerializationError):
        plotly_json({"type": "scatter", "x": [math.inf]}, "Invalid")
    with pytest.raises(VisualizationSerializationError):
        plotly_json({"type": "not-a-chart"}, "Invalid")
    frame = pd.DataFrame({"a": [1.0, 2, 3]})
    eda = EDAEngine().analyze(frame)
    with pytest.raises(VisualizationError):
        VisualizationEngine().generate(frame.iloc[:1], eda)


@pytest.mark.parametrize(
    "values",
    [
        {"max_total_charts": -1},
        {"max_scatter_points": 10001},
        {"min_histogram_bins": 20, "max_histogram_bins": 5},
        {"max_categories": 2, "top_n_categories": 10},
        {"strong_correlation_threshold": math.nan},
        {"max_label_length": 1000},
    ],
)
def test_configuration_rejects_unsafe_limits(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        VisualizationOptions.model_validate(values)


def test_environment_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VISUALIZATION_MAX_TOTAL_CHARTS", "2")
    monkeypatch.setenv("VISUALIZATION_MAX_SCATTER_POINTS", "17")
    settings = Settings()
    assert settings.visualization_options().max_total_charts == 2
    assert settings.visualization_options().max_scatter_points == 17
    monkeypatch.setenv("VISUALIZATION_MAX_HISTOGRAM_BINS", "2")
    with pytest.raises(ValidationError):
        Settings()


def test_empty_unsuitable_and_stable_column_order() -> None:
    assert not report(pd.DataFrame()).charts
    assert not report(pd.DataFrame(index=range(3))).charts
    assert not report(pd.DataFrame({"notes": ["private prose"] * 3})).charts
    frame = pd.DataFrame({"b": [3.0, 2, 1], "a": [1.0, 2, 3]})
    assert report(frame) == report(frame[["a", "b"]])


@pytest.mark.parametrize("name", ["password", "access_token", "clientSecret", "session_cookie"])
def test_credential_name_guard(name: str) -> None:
    result = report(pd.DataFrame({name: ["sensitive-A", "sensitive-B", None] * 4}))
    assert not result.charts
    assert result.omitted_charts[0].reason == "sensitive_column_excluded"
    assert "sensitive-A" not in result.model_dump_json()
