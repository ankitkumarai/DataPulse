"""Independent aggregate, diversity, boundedness, projection, and export contracts."""

import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from matplotlib.figure import Figure
from pandas.testing import assert_frame_equal

from backend.app.analysis.analysis import EDAEngine
from backend.app.export.errors import ExportError
from backend.app.export.renderer import draw_chart
from backend.app.export.validators import static_spec
from backend.app.visualization.intelligence import canonical, collect
from backend.app.visualization.models import ChartType, IntelligenceOptions, VisualizationOptions
from backend.app.visualization.rules import Candidate
from backend.tests.test_visualization import charts, report, trace


def example(name: str) -> pd.DataFrame:
    i = np.arange(120, dtype=float)
    if name == "employee":
        return pd.DataFrame(
            {
                "employee_id": range(120),
                "gender": ["A", "B"] * 60,
                "education": ["College", "Graduate", "School"] * 40,
                "department": ["Operations", "Research", "Support", "Sales"] * 30,
                "joining_year": [2020, 2021, 2022, 2023, 2024] * 24,
                "age": 20 + i / 4,
                "salary": 30000 + i * 110 + i % 7 * 50,
                "experience": i / 6,
                "study_hours": i / 10,
                "score": 20 + i * 0.5 + i % 3,
                "optional": [None, "yes", "no"] * 40,
            }
        )
    if name == "student":
        return pd.DataFrame(
            {
                "student_id": range(120),
                "gender": ["A", "B"] * 60,
                "education": ["Level A", "Level B", "Level C"] * 40,
                "age": 16 + i / 30,
                "study_hours": i / 10,
                "attendance": 60 + i / 3,
                "math_score": 20 + i / 2,
                "science_score": 21 + i / 2 + i % 5,
            }
        )
    return pd.DataFrame(
        {
            "order_date": pd.date_range("2025-01-01", periods=30).repeat(4),
            "category": ["A", "B", "C"] * 40,
            "region": ["East", "West"] * 60,
            "sales": 100 + i * 10,
            "profit": 10 + i * 2 + i % 7,
            "quantity": 1 + i % 10,
        }
    )


@pytest.mark.parametrize("name", ["employee", "student", "sales"])
@pytest.mark.parametrize("renamed", [False, True])
def test_diverse_generic_examples(name: str, renamed: bool) -> None:
    frame = example(name)
    identifiers = [n for n in frame if str(n).endswith("_id")]
    frame = frame.drop(columns=identifiers)
    if renamed:
        frame.columns = [f"col_{i}" for i in range(len(frame.columns))]
    result = report(frame)
    kinds = {c.chart_type for c in result.charts}
    assert {
        ChartType.DONUT,
        ChartType.BAR,
        ChartType.HISTOGRAM,
        ChartType.BOX,
        ChartType.SCATTER,
        ChartType.CORRELATION_HEATMAP,
    } <= kinds
    if name != "student":
        assert {ChartType.LINE, ChartType.AREA} <= kinds
    assert 10 <= len(result.charts) <= 20
    assert all(c.intent and c.selection_reason and c.selection_score > 0 for c in result.charts)
    for chart in result.charts:
        spec = static_spec(chart)
        figure = Figure(figsize=(8, 6))
        draw_chart(figure, spec, chart.chart_type, (0.15, 0.2, 0.7, 0.65))
        figure.clear()


@pytest.mark.parametrize("count", [2, 3, 6, 7, 21])
def test_composition_thresholds(count: int) -> None:
    frame = pd.DataFrame({"segment": pd.Categorical([f"c{i}" for i in range(count)] * 8)})
    result = report(frame)
    assert bool(charts(result, ChartType.DONUT)) == (count <= 6)


def test_composition_dominance_near_unique_protected_and_style() -> None:
    for values in (["a"] * 99 + ["b"], ["a", "b", "c"]):
        assert not charts(report(pd.DataFrame({"segment": values})), ChartType.DONUT)
    assert not report(pd.DataFrame({"customer_id": ["a", "b"] * 10})).charts
    result = report(
        pd.DataFrame({"segment": ["a", "b"] * 10}),
        VisualizationOptions(intelligence=IntelligenceOptions(composition_style="pie")),
    )
    pie = charts(result, ChartType.PIE)[0]
    assert trace(pie)["values"] == [10, 10]
    assert not charts(result, ChartType.DONUT)
    static_spec(pie)


def test_group_sums_medians_and_cumulative_values() -> None:
    frame = pd.DataFrame(
        {
            "segment": ["a", "b"] * 6,
            "sales": list(range(1, 13)),
            "year": [2020] * 4 + [2021] * 4 + [2022] * 4,
        }
    )
    result = report(frame)
    grouped = next(c for c in result.charts if c.data_columns == ("segment", "sales"))
    assert grouped.aggregation == "sum"
    assert trace(grouped)["y"] == [42, 36]
    area = charts(result, ChartType.AREA)[0]
    assert area.aggregation == "cumulative_sum"
    assert trace(area)["y"] == [10, 36, 78]
    frame = pd.DataFrame(
        {"segment": ["a"] * 6 + ["b"] * 6, "value": [1, 1, 2, 2, 3, 1000, 2, 2, 4, 4, 6, 2000]}
    )
    grouped = next(c for c in report(frame).charts if c.data_columns == ("segment", "value"))
    assert grouped.aggregation == "median"
    assert trace(grouped)["y"] == [4, 2]


def test_year_counts_heatmap_reuse_and_read_only() -> None:
    frame = example("employee")
    result = report(frame)
    line = next(c for c in result.charts if c.aggregation == "period_count")
    assert trace(line)["y"] == [24] * 5
    assert trace(line)["x"] == [f"{y}-01-01T00:00:00" for y in range(2020, 2025)]
    area = charts(result, ChartType.AREA)[0]
    assert trace(area)["y"] == [24, 48, 72, 96, 120]
    heatmap = charts(result, ChartType.CORRELATION_HEATMAP)[0]
    eda = EDAEngine().analyze(frame)
    indexes = [eda.correlations.columns.index(n) for n in heatmap.data_columns]
    assert trace(heatmap)["z"] == [
        [eda.correlations.matrix[i][j] for j in indexes] for i in indexes
    ]
    assert "employee_id" not in heatmap.data_columns


def test_strict_text_projection_does_not_change_analytical_truth() -> None:
    frame = pd.DataFrame(
        {
            "a": [str(i) for i in range(12)],
            "b": [str(i * 2) for i in range(12)],
            "code": [f"{i:04}" for i in range(12)],
            "bad": ["1", "2", "=1+2"] * 4,
            "date": ["2025-01-01", "2025-01-02", "2025-01-03"] * 4,
        }
    )
    before = frame.copy(deep=True)
    eda = EDAEngine().analyze(frame)
    assert not eda.numeric_analysis
    result = report(frame, eda=eda)
    assert {c.data_columns for c in charts(result, ChartType.HISTOGRAM)} == {("a",), ("b",)}
    assert charts(result, ChartType.LINE)
    assert all(c.warnings for c in charts(result, ChartType.HISTOGRAM))
    assert_frame_equal(frame, before)
    assert not eda.numeric_analysis


def test_closed_export_rejects_modified_new_specs() -> None:
    result = report(example("employee"))
    for kind in (ChartType.DONUT, ChartType.AREA, ChartType.CORRELATION_HEATMAP):
        chart = charts(result, kind)[0]
        spec = json.loads(json.dumps(chart.plotly_spec))
        spec["data"][0]["transforms"] = [{"type": "filter"}]
        with pytest.raises(ExportError):
            static_spec(chart.model_copy(update={"plotly_spec": spec}))


def test_canonical_deduplication() -> None:
    item = Candidate(ChartType.PIE, ("a",), 30, "composition", {})
    assert canonical(item) == canonical(replace(item, kind=ChartType.DONUT))
    item = Candidate(ChartType.SCATTER, ("b", "a"), 40, "relationship", {})
    assert canonical(item) == canonical(replace(item, columns=("a", "b")))
    assert canonical(item) != canonical(replace(item, aggregation="mean"))


def test_boolean_encodings_do_not_become_numeric_distributions() -> None:
    result = report(pd.DataFrame({"flag": [0, 1] * 20, "boolean": [True, False] * 20}))
    assert not charts(result, ChartType.HISTOGRAM)
    assert not charts(result, ChartType.BOX)
    assert not charts(result, ChartType.SCATTER)
    assert any(c.reason == "binary_numeric_encoding" for c in result.omitted_charts)


def test_candidate_and_family_bounds() -> None:
    frame = pd.DataFrame({f"c{i}": np.arange(60) * (i + 1) for i in range(110)})
    options = VisualizationOptions(
        max_total_charts=6,
        intelligence=IntelligenceOptions(
            max_candidates=20, max_heatmap_columns=5, max_scatter_pairs=4, max_box_charts=1
        ),
    )
    selected = collect(frame, EDAEngine().analyze(frame), options)
    assert len([c for c in selected if not c.omission]) <= 20
    result = report(frame, options)
    assert len(result.charts) <= 6
    assert len(charts(result, ChartType.BOX)) <= 1
    assert all(len(c.data_columns) <= 5 for c in charts(result, ChartType.CORRELATION_HEATMAP))
