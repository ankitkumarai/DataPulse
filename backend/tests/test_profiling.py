"""Independent exact-statistics, semantic-rule, and non-mutation tests."""

import json
import math
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pydantic import ValidationError

from backend.app.profiling.models import ColumnProfile, DatasetProfile, ProfileOptions, SemanticType
from backend.app.profiling.profiler import DatasetProfiler

DATASET_ID = UUID("11111111-1111-4111-8111-111111111111")


def profile(frame: pd.DataFrame, options: ProfileOptions | None = None) -> DatasetProfile:
    return DatasetProfiler(options).profile(frame, dataset_id=DATASET_ID)


def column(series: pd.Series, name: str = "value") -> ColumnProfile:
    return profile(pd.DataFrame({name: series})).columns[0]


def test_basic_dataset_summary_and_numeric_statistics() -> None:
    frame = pd.DataFrame(
        {
            "id": [10, 11, 12, 13],
            "age": [20, 30, 40, 50],
            "salary": [100.0, 200.0, 300.0, 400.0],
            "department": ["North", "South", "North", "South"],
        }
    )
    result = profile(frame)
    assert result.row_count == 4
    assert result.column_count == 4
    assert result.memory_usage_bytes == int(frame.memory_usage(index=True, deep=True).sum())
    assert result.semantic_type_counts["numeric"] == 2
    assert result.semantic_type_counts["identifier"] == 1
    assert result.semantic_type_counts["categorical"] == 1
    assert sum(result.semantic_type_counts.values()) == 4
    assert result.potential_identifier_columns == ("id",)
    assert result.missing_cell_count == result.duplicate_row_count == 0
    salary = result.columns[2].numeric_statistics
    assert salary is not None
    assert salary.count == salary.finite_count == 4
    assert salary.mean == salary.median == 250
    assert salary.min == 100
    assert salary.max == 400
    assert salary.std == pytest.approx(math.sqrt(50000 / 3))
    assert salary.q1 == 175
    assert salary.q3 == 325
    assert salary.iqr == 150
    assert salary.skewness == pytest.approx(0)


def test_missing_unique_and_duplicate_denominators() -> None:
    frame = pd.DataFrame({"a": [1.0, 1.0, None, None], "b": ["x", "x", None, None]})
    result = profile(frame)
    assert result.missing_cell_count == 4
    assert result.missing_percentage == 50
    assert result.duplicate_row_count == 2
    assert result.duplicate_row_percentage == 50
    for value in result.columns:
        assert value.missing_count == value.non_null_count == 2
        assert value.missing_percentage == 50
        assert value.unique_count == 1
        assert value.unique_percentage == 50  # One unique among two non-null values.
        assert value.is_constant


@pytest.mark.parametrize(
    ("name", "series", "expected"),
    [
        ("age", pd.Series([20, 21, 22]), "numeric"),
        ("salary", pd.Series([10.5, 20.5, 30.5]), "numeric"),
        ("gender", pd.Series(["F", "M", "F"]), "categorical"),
        ("description", pd.Series(["short", "tiny", "short"]), "text"),
        ("created_at", pd.Series(pd.date_range("2025-01-01", periods=3)), "datetime"),
        ("customer_id", pd.Series([1, 2, 3]), "identifier"),
        ("customerId", pd.Series(["001", "002", "003"], dtype=object), "identifier"),
        ("is_active", pd.Series([True, False, True]), "boolean"),
        ("is_active", pd.Series(["true", "false", "TRUE"]), "boolean"),
        ("flag", pd.Series([" yes ", "no", "YES"]), "boolean"),
        ("flag", pd.Series(["true", "no", "false"]), "categorical"),
        ("flag", pd.Series(["0", "1", "0"]), "text"),
        ("age", pd.Series([20, 21, 22], dtype=object), "numeric"),
        ("salary", pd.Series(["001", "2.50", "3e2"], dtype=object), "text"),
        ("created_at", pd.Series(["2025-01-01", "2025-01-02"]), "datetime_candidate"),
        ("created_at", pd.Series(["01/02/2025", "02/03/2025"]), "categorical"),
        ("created_at", pd.Series(["2025-02-30", "2025-02-28"]), "categorical"),
        ("created_at", pd.Series(["20250101", "20250102"]), "text"),
        ("region", pd.Series(pd.Categorical(["A", "B", "A"])), "categorical"),
        ("email", pd.Series(["a@example.test", "b@example.test", "c@example.test"]), "text"),
        ("paid", pd.Series([1, 2, 3]), "numeric"),
        ("customer_id", pd.Series([1, 1, 2]), "numeric"),
        ("customer_id", pd.Series([1, 2]), "numeric"),
        ("customer_id", pd.Series([1, 2, 3, None]), "numeric"),
        ("customer_id", pd.Series([1, "two", 3], dtype=object), "unknown"),
        ("value", pd.Series([1, "two", True], dtype=object), "unknown"),
        ("value", pd.Series([1 + 2j, 2 + 3j]), "unknown"),
    ],
    ids=[
        "age",
        "salary",
        "gender",
        "description",
        "datetime",
        "id",
        "camel-id",
        "bool",
        "bool-text",
        "yes-no",
        "mixed-bool-family",
        "binary-text",
        "object-numbers",
        "numeric-text",
        "iso-dates",
        "ambiguous-dates",
        "invalid-date",
        "digits-not-date",
        "category-dtype",
        "email",
        "not-id-substring",
        "repeated-id",
        "tiny-id",
        "sparse-id",
        "mixed-id",
        "mixed-values",
        "complex",
    ],
)
def test_semantic_rules(name: str, series: pd.Series, expected: SemanticType) -> None:
    result = column(series, name)
    assert result.semantic_type == expected
    assert result.pandas_dtype == str(series.dtype)
    assert result.inference_reasons


def test_numeric_like_is_explicit_without_coercion() -> None:
    series = pd.Series(["001", "2.50", "3e2", None], dtype=object)
    result = column(series, "salary")
    assert result.numeric_like
    assert result.numeric_statistics is None
    assert result.inferred_dtype == "string"
    assert series.tolist() == ["001", "2.50", "3e2", None]


def test_unique_sequences_need_additional_evidence() -> None:
    result = column(pd.Series(range(100)), "salary")
    assert "integer_sequence" in result.identifier_signals
    assert "high_uniqueness" in result.identifier_signals
    assert result.is_high_cardinality
    assert not result.is_potential_identifier
    assert result.semantic_type == "numeric"


def test_uuid_patterns_are_identifier_evidence() -> None:
    result = column(pd.Series([str(UUID(int=index)) for index in range(1, 4)]), "reference")
    assert result.semantic_type == "identifier"
    assert result.identifier_signals == ("high_uniqueness", "uuid_pattern")


def test_high_cardinality_text_does_not_expose_values() -> None:
    frame = pd.DataFrame({"value": [f"secret-{index}" for index in range(30)]})
    result = profile(frame)
    value = result.columns[0]
    assert value.semantic_type == "text"
    assert value.is_high_cardinality
    assert value.categorical_statistics is None
    assert value.text_statistics is not None
    assert value.text_statistics.minimum_length == 8
    assert value.text_statistics.maximum_length == 9
    assert value.text_statistics.average_length == pytest.approx(260 / 30)
    assert "secret-" not in result.model_dump_json()


def test_low_cardinality_prose_and_long_strings_are_text() -> None:
    for name, values in [("comments", ["private note"] * 3), ("value", ["private" * 20] * 3)]:
        result = column(pd.Series(values), name)
        assert result.semantic_type == "text"
        assert result.is_constant
        assert result.categorical_statistics is None
        assert "private" not in result.model_dump_json()


def test_categorical_frequency_limits_ties_and_nulls() -> None:
    frame = pd.DataFrame({"region": ["South", "North", "South", "North", "West", None]})
    result = profile(frame, ProfileOptions(top_n=2)).columns[0]
    stats = result.categorical_statistics
    assert stats is not None
    assert stats.top_value == "South"
    assert stats.top_value_count == 2
    assert stats.top_value_percentage == 40
    assert [(value.value, value.count) for value in stats.top_categories] == [
        ("South", 2),
        ("North", 2),
    ]


def test_categorical_dtype_tie_order_is_appearance_not_category_order() -> None:
    values = pd.Series(pd.Categorical(["b", "a"], categories=["a", "b", "unused"]))
    stats = column(values).categorical_statistics
    assert stats is not None
    assert [entry.value for entry in stats.top_categories] == ["b", "a"]


def test_category_labels_are_bounded_and_marked() -> None:
    result = profile(
        pd.DataFrame({"region": ["longlabel", "longlabel"]}),
        ProfileOptions(category_label_max_length=4),
    ).columns[0]
    stats = result.categorical_statistics
    assert stats is not None
    assert stats.top_value == "long"
    assert stats.top_value_truncated
    assert stats.top_categories[0].value_truncated


@pytest.mark.parametrize(
    "dtype", ["float64", "Int64", "Float64", "boolean", "datetime64[ns]", "object"]
)
def test_all_null_columns(dtype: str) -> None:
    result = column(pd.Series([None, None, None], dtype=dtype))
    assert result.missing_count == 3
    assert result.missing_percentage == 100
    assert result.non_null_count == result.unique_count == 0
    assert result.unique_percentage == 0
    assert result.is_all_null
    assert not result.is_constant
    if result.numeric_statistics:
        assert result.numeric_statistics.finite_count == 0
        assert result.numeric_statistics.mean is None
        assert result.numeric_statistics.std is None
    json.dumps(result.model_dump(mode="json"), allow_nan=False)


@pytest.mark.parametrize("values", [[5.0], [5.0, 5.0, 5.0], [1.0, 2.0]])
def test_small_and_constant_numeric_samples(values: list[float]) -> None:
    result = column(pd.Series(values))
    stats = result.numeric_statistics
    assert stats is not None
    assert stats.skewness is None
    if len(values) == 1:
        assert stats.std is None
    elif len(set(values)) == 1:
        assert stats.std == stats.iqr == 0
        assert result.is_constant


def test_skewed_numeric_distribution() -> None:
    values = pd.Series([1.0, 1.0, 1.0, 2.0, 100.0])
    stats = column(values).numeric_statistics
    assert stats is not None
    assert stats.skewness is not None and stats.skewness > 2
    assert stats.mean == pytest.approx(21)
    assert stats.median == 1
    assert stats.max == 100


def test_infinities_are_separate_from_missing_and_excluded_from_statistics() -> None:
    result = profile(pd.DataFrame({"value": [1.0, 3.0, math.nan, math.inf, -math.inf]}))
    value = result.columns[0]
    stats = value.numeric_statistics
    assert stats is not None
    assert value.missing_count == 1
    assert value.non_null_count == stats.count == 4
    assert stats.finite_count == 2
    assert stats.mean == stats.median == 2
    assert stats.positive_infinity_count == stats.negative_infinity_count == 1
    assert result.positive_infinity_count == result.negative_infinity_count == 1
    json.dumps(result.model_dump(mode="json"), allow_nan=False)


def test_only_infinities_and_extreme_finite_values_serialize_safely() -> None:
    for values in ([math.inf, -math.inf], [1e308, 1e308, -1e308], [1e-300, 2e-300, 3e-300]):
        result = profile(pd.DataFrame({"value": values}))
        json.dumps(result.model_dump(mode="json"), allow_nan=False)


def test_extreme_magnitudes_do_not_silently_overflow_or_underflow_moments() -> None:
    huge = column(pd.Series([1e308, 1e308, 1e308])).numeric_statistics
    tiny = column(pd.Series([1e-300, 2e-300, 3e-300])).numeric_statistics
    assert huge is not None and tiny is not None
    assert huge.mean == 1e308
    assert huge.std == 0
    assert tiny.mean is not None and math.isclose(tiny.mean, 2e-300, rel_tol=1e-12, abs_tol=0)
    assert tiny.std is not None and math.isclose(tiny.std, 1e-300, rel_tol=1e-12, abs_tol=0)
    assert tiny.skewness == pytest.approx(0)


def test_unrepresentable_finite_decimals_are_not_counted_as_infinity() -> None:
    stats = column(pd.Series([Decimal("1e999"), Decimal("2")], dtype=object)).numeric_statistics
    assert stats is not None
    assert stats.unrepresentable_count == 1
    assert stats.positive_infinity_count == 0
    assert stats.mean == 2


def test_native_object_numeric_values_and_decimal() -> None:
    result = column(pd.Series([Decimal("1.25"), Decimal("2.75"), None], dtype=object))
    assert result.pandas_dtype == "object"
    assert result.semantic_type == "numeric"
    assert result.numeric_statistics is not None
    assert result.numeric_statistics.mean == 2


def test_actual_datetime_range_and_iso_candidates() -> None:
    for series, candidate in [
        (
            pd.Series([datetime(2025, 1, 1), datetime(2025, 1, 3), None], dtype="datetime64[ns]"),
            False,
        ),
        (pd.Series([date(2025, 1, 1), date(2025, 1, 3), None], dtype=object), False),
        (pd.Series(["2025-01-01", "2025-01-03", None]), True),
    ]:
        stats = column(series, "date").datetime_statistics
        assert stats is not None
        assert stats.is_candidate == candidate
        assert stats.count == 2
        assert stats.minimum_datetime == "2025-01-01T00:00:00"
        assert stats.maximum_datetime == "2025-01-03T00:00:00"
        assert stats.date_range_seconds == 172800


def test_timezone_aware_dates_are_summarized_in_utc() -> None:
    stats = column(
        pd.Series(["2025-01-01T12:00:00+02:00", "2025-01-01T10:00:00Z"])
    ).datetime_statistics
    assert stats is not None and stats.is_candidate
    assert stats.minimum_datetime == stats.maximum_datetime == "2025-01-01T10:00:00+00:00"
    assert stats.date_range_seconds == 0


def test_mixed_timezone_awareness_is_reported_without_comparing() -> None:
    series = pd.Series([datetime(2025, 1, 1), datetime(2025, 1, 2, tzinfo=UTC)], dtype=object)
    stats = column(series, "created_at").datetime_statistics
    assert stats is not None
    assert stats.warning == "mixed_timezone_awareness"
    assert stats.minimum_datetime is None


@pytest.mark.parametrize(
    "frame",
    [pd.DataFrame(), pd.DataFrame({"x": pd.Series(dtype="float64")}), pd.DataFrame(index=range(3))],
)
def test_empty_dataframes_have_defined_results(frame: pd.DataFrame) -> None:
    result = profile(frame)
    assert result.missing_percentage == 0
    assert result.row_count == len(frame.index)
    assert result.duplicate_row_count == (2 if len(frame.index) == 3 else 0)
    json.dumps(result.model_dump(mode="json"), allow_nan=False)


def test_exact_determinism_and_read_only_dataframe() -> None:
    frame = pd.DataFrame(
        {
            "id": pd.Series([1, 2, 3, None], dtype="Int64"),
            "amount": [1.0, math.inf, math.nan, -math.inf],
            "region": pd.Categorical(["B", "A", "B", None]),
            "comment": ["private", "text", "private", None],
            "timestamp": pd.date_range("2025-01-01", periods=4, tz="UTC"),
            "mixed": pd.Series([1, "x", None, True], dtype=object),
        }
    )
    frame.index = pd.Index([5, 5, 8, 9], name="original_index")
    frame.attrs["source"] = "preserve"
    before = frame.copy(deep=True)
    first, second = profile(frame), profile(frame)
    assert first.model_dump_json() == second.model_dump_json()
    assert_frame_equal(frame, before, check_exact=True)
    assert frame.attrs == before.attrs
    assert "private" not in first.model_dump_json()


@pytest.mark.parametrize(
    "frame",
    [pd.DataFrame([[1, 2]], columns=["a", "a"]), pd.DataFrame({"": [1]}), pd.DataFrame({1: [1]})],
)
def test_invalid_direct_dataframe_headers_are_rejected(frame: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="column names"):
        profile(frame)


def test_nested_cells_are_explicitly_unsupported() -> None:
    frame = pd.DataFrame({"nested": [[1, 2], {"a": 1}]})
    before = frame.copy(deep=True)
    with pytest.raises(ValueError, match="scalar cells"):
        profile(frame)
    assert_frame_equal(frame, before)


def test_options_validate_and_control_cardinality() -> None:
    for top_n in (0, 21):
        with pytest.raises(ValidationError):
            ProfileOptions(top_n=top_n)
    result = profile(
        pd.DataFrame({"label": ["a", "b", "c"]}),
        ProfileOptions(high_cardinality_min_unique=3, high_cardinality_min_ratio=1),
    )
    assert result.high_cardinality_columns == ("label",)
