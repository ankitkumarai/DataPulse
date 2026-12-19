"""Analytical correctness, finite JSON, bounded relationships, and immutability."""

import json
import math
from uuid import UUID

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pydantic import ValidationError

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import EDAOptions, EDAReport, FindingType, Shape
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.quality.engine import QualityEngine


def analyze(frame: pd.DataFrame, options: EDAOptions | None = None) -> EDAReport:
    snapshot = frame.copy(deep=True)
    profile = DatasetProfiler().profile(frame, dataset_id=UUID(int=1))
    quality = QualityEngine().evaluate(profile)
    before_profile, before_quality = profile.model_dump_json(), quality.model_dump_json()
    engine = EDAEngine(options)
    result = engine.analyze(frame)
    assert result == engine.analyze(frame)
    assert_frame_equal(frame, snapshot, check_exact=True)
    assert profile.model_dump_json() == before_profile
    assert quality.model_dump_json() == before_quality
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    return result


@pytest.mark.parametrize("dtype", ["float64", "Float64", "Int64", "object"])
def test_numeric_summary_quantiles_and_signs(dtype: str) -> None:
    frame = pd.DataFrame({"amount": pd.Series([-2, -1, 0, 1, 2, None], dtype=dtype)})
    report = analyze(frame)
    numeric = report.numeric_analysis[0]
    assert numeric.statistics.mean == numeric.statistics.median == 0
    assert numeric.statistics.std == pytest.approx(math.sqrt(2.5))
    assert (numeric.negative_count, numeric.zero_count, numeric.positive_count) == (2, 1, 2)
    assert numeric.missing_count == report.missing_cell_count == 1
    assert numeric.quantiles == pytest.approx(
        {"p01": -1.96, "p05": -1.8, "p25": -1, "p50": 0, "p75": 1, "p95": 1.8, "p99": 1.96}
    )
    assert numeric.distribution_shape == Shape.SYMMETRIC


@pytest.mark.parametrize(
    ("values", "shape"),
    [
        ([], Shape.INSUFFICIENT),
        ([None, None], Shape.INSUFFICIENT),
        ([1], Shape.INSUFFICIENT),
        ([1, 2], Shape.INSUFFICIENT),
        ([2, 2, 2], Shape.CONSTANT),
        ([0, 0, 0, 0, 100], Shape.RIGHT),
        ([-100, 0, 0, 0, 0], Shape.LEFT),
    ],
)
def test_distribution_and_small_samples(values: list[float | None], shape: Shape) -> None:
    report = analyze(pd.DataFrame({"amount": pd.Series(values, dtype="float64")}))
    numeric = report.numeric_analysis[0]
    assert numeric.distribution_shape == shape
    if len(values) == 1:
        assert all(value == 1 for value in numeric.quantiles.values())
    if not any(value is not None for value in values):
        assert all(value is None for value in numeric.quantiles.values())
    assert "normal distribution" not in report.model_dump_json()


def test_nonfinite_and_extreme_values() -> None:
    frame = pd.DataFrame({"amount": [math.inf, -math.inf, 0, 2, None]})
    result = analyze(frame).numeric_analysis[0]
    assert (
        result.statistics.positive_infinity_count == result.statistics.negative_infinity_count == 1
    )
    assert result.statistics.finite_count == 2
    assert result.positive_count == result.zero_count == 1
    assert result.negative_count == 0
    assert result.missing_count == 1
    huge = pd.DataFrame({"amount": pd.Series([10**400, 1, None], dtype=object)})
    report = analyze(huge)
    assert report.numeric_analysis[0].unavailable_reason
    assert not report.correlations.columns
    extreme = analyze(pd.DataFrame({"a": [-1e308, 0, 1e308], "b": [1e308, 0, -1e308]}))
    assert extreme.correlations.matrix[0][1] == pytest.approx(-1)
    assert extreme.numeric_analysis[0].quantiles["p99"] is not None


@pytest.mark.parametrize("values", [["a", "b", "a"], ["a"] * 10, [None] * 3, []])
def test_categorical(values: list[str | None]) -> None:
    report = analyze(pd.DataFrame({"region": pd.Series(values, dtype="category")}))
    if not any(value is not None for value in values):
        assert report.feature_types["unknown"] == ("region",)
        assert not report.categorical_analysis
        return
    cat = report.categorical_analysis[0]
    assert cat.missing_count == values.count(None)
    assert cat.unique_count == len({value for value in values if value is not None})
    if values and values[0] == "a":
        assert cat.top_values[0].value == "a"
    if len(values) == 10:
        assert cat.top_category_percentage == 100
        assert any(f.type == FindingType.CATEGORICAL for f in report.findings)


def test_top_n_and_label_bounds() -> None:
    values = ["x" * 70, "b", "c", "d", "e"] * 2
    report = analyze(
        pd.DataFrame({"region": pd.Series(values, dtype="category")}),
        EDAOptions(top_n_categories=2),
    )
    cat = report.categorical_analysis[0]
    assert [entry.count for entry in cat.top_values] == [2, 2]
    assert cat.top_values[0].value == "x" * 64
    assert cat.top_values[0].value_truncated
    assert cat.omitted_category_count == 3
    assert "x" * 70 not in report.model_dump_json()


@pytest.mark.parametrize("dates", [[], [None], ["2025-01-01"], ["2025-01-01", "2025-01-03", None]])
def test_datetime(dates: list[str | None]) -> None:
    report = analyze(pd.DataFrame({"event_time": pd.to_datetime(pd.Series(dates, dtype=object))}))
    result = report.datetime_analysis[0]
    assert result.missing_count == dates.count(None)
    if len(dates) == 3:
        assert result.statistics.date_range_seconds == 172800
    if not dates or dates == [None]:
        assert result.statistics.minimum_datetime is None


def test_text_lightweight_and_private() -> None:
    values = ["secret prose", "", "   ", None, "z" * 10000]
    result = analyze(pd.DataFrame({"notes": values}))
    text = result.text_analysis[0]
    assert text.non_null_count == 4 and text.missing_count == 1
    assert text.min_length == 0 and text.max_length == 10000
    assert text.median_length == (3 + 12) / 2
    assert text.empty_string_count == text.whitespace_only_count == 1
    assert "secret prose" not in result.model_dump_json()
    assert "z" * 100 not in result.model_dump_json()


def test_positive_negative_and_weak_correlations() -> None:
    report = analyze(
        pd.DataFrame(
            {
                "a": [-2.0, -1, 0, 1, 2],
                "b": [-4.0, -2, 0, 2, 4],
                "c": [4.0, 2, 0, -2, -4],
                "d": [4.0, 1, 0, 1, 4],
            }
        )
    )
    correlation = report.correlations
    assert correlation.columns == ("a", "b", "c", "d")
    assert correlation.matrix[0][1] == pytest.approx(1)
    assert correlation.matrix[0][2] == pytest.approx(-1)
    assert correlation.matrix[0][3] == pytest.approx(0)
    assert len(correlation.strong_pairs) == 3
    assert len({(pair.column_a, pair.column_b) for pair in correlation.strong_pairs}) == 3
    assert all(pair.column_a != pair.column_b for pair in correlation.strong_pairs)
    assert report.relationships == correlation.strong_pairs
    assert sum(f.type == FindingType.CORRELATION for f in report.findings) == 3


def test_pairwise_missingness_constants_and_identifiers() -> None:
    frame = pd.DataFrame(
        {
            "a": [1.0, 2, 3, None, math.inf],
            "b": [2.0, 4, 6, 8, 10],
            "constant": [1.0] * 5,
            "customer_id": [1, 2, 3, 4, 5],
            "bool": [True, False, True, False, True],
        }
    )
    report = analyze(frame)
    corr = report.correlations
    assert corr.columns == ("a", "b", "constant")
    assert corr.pair_counts[0][1] == 3
    assert corr.matrix[0][1] == pytest.approx(1)
    assert all(row[2] is None for row in corr.matrix)
    assert {ex.column_name for ex in corr.excluded_columns} == {"customer_id", "bool"}
    assert all(num.column_name != "customer_id" for num in report.numeric_analysis)


def test_correlation_limit_and_insufficient_overlap() -> None:
    frame = pd.DataFrame({"c": [1.0, 2, 3], "b": [3.0, 2, 1], "a": [1.0, 2, None]})
    report = analyze(frame, EDAOptions(max_correlation_columns=2))
    assert report.correlations.columns == ("a", "b")
    assert report.correlations.matrix[0][1] is None
    assert report.correlations.excluded_columns[0].column_name == "c"
    assert report.correlations.excluded_columns[0].reason == "correlation_column_limit"
    assert len(report.numeric_analysis) == 3


def test_empty_zero_columns_one_numeric_and_no_numeric() -> None:
    for frame in (pd.DataFrame(), pd.DataFrame(index=range(3)), pd.DataFrame({"city": ["a", "b"]})):
        assert analyze(frame).correlations.matrix == ()
    report = analyze(pd.DataFrame({"a": [1.0, 2, 3]}))
    assert report.correlations.matrix[0][0] == pytest.approx(1)
    assert not report.correlations.strong_pairs


def test_mixed_types_high_cardinality_and_duplicate_index() -> None:
    frame = pd.DataFrame({"mixed": [1, "x", None], "amount": [1.0, 2, 3]}, index=[1, 1, 1])
    report = analyze(frame)
    assert report.feature_types["unknown"] == ("mixed",)
    assert report.correlations.columns == ("amount",)
    high = analyze(pd.DataFrame({"notes": [f"private prose {i}" for i in range(30)]}))
    assert high.flags["has_high_cardinality_columns"]
    assert any(f.type == FindingType.CARDINALITY for f in high.findings)


def test_findings_and_column_order_are_stable() -> None:
    frame = pd.DataFrame({"b": [0.0, 0, 0, 100], "a": ["x", "x", "x", "x"]})
    report = analyze(frame)
    assert report == analyze(frame[["a", "b"]])
    assert len({f.finding_id for f in report.findings}) == len(report.findings)
    assert all(f.evidence and f.severity == "info" for f in report.findings)


@pytest.mark.parametrize(
    "options",
    [
        {"top_n_categories": 0},
        {"max_correlation_columns": 101},
        {"strong_correlation_threshold": math.nan},
        {"minimum_correlation_pairs": 1},
    ],
)
def test_invalid_options(options: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EDAOptions.model_validate(options)
