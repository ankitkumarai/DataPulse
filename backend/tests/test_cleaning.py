"""Explicit primitives, safe failure, postconditions, and original-frame preservation."""

import json
import math
from datetime import datetime

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pydantic import JsonValue, ValidationError

from backend.app.cleaning.errors import CleaningError, CleaningValidationError, InvalidColumn
from backend.app.cleaning.models import CleaningOutput, CleaningPlan
from backend.app.cleaning.operations import apply_operation
from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.cleaning.validators import validate_step


def operation(
    kind: str, column: str | None = "value", **parameters: JsonValue
) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {
        "operation_type": kind,
        "reason": "Explicit test request",
        "parameters": parameters,
    }
    if kind not in {"remove_duplicates", "drop_all_null_columns", "drop_constant_columns"}:
        result["column_name"] = column
    return result


def plan(*specs: dict[str, JsonValue]) -> CleaningPlan:
    return CleaningPlan.model_validate(
        {
            "operations": [
                {**spec, "operation_id": f"step-{index}"} for index, spec in enumerate(specs)
            ]
        }
    )


def clean(frame: pd.DataFrame, *specs: dict[str, JsonValue]) -> CleaningOutput:
    snapshot = frame.copy(deep=True)
    result = CleaningPipeline().run(frame, plan(*specs))
    assert_frame_equal(frame, snapshot, check_exact=True)
    assert frame.attrs == snapshot.attrs
    assert result.cleaned_dataframe is not frame
    assert result.metadata.validation_result.passed
    json.dumps(result.metadata.model_dump(mode="json"), allow_nan=False)
    return result


@pytest.mark.parametrize("values", [[], [1, 2, 3], [1, 2, 1], [1, 1, 1]])
@pytest.mark.parametrize("keep", ["first", "last"])
def test_duplicate_removal(values: list[int], keep: str) -> None:
    frame = pd.DataFrame({"value": values})
    result = clean(frame, operation("remove_duplicates", keep=keep))
    expected = (
        list(dict.fromkeys(values))
        if keep == "first"
        else list(reversed(dict.fromkeys(reversed(values))))
    )
    assert result.cleaned_dataframe["value"].tolist() == expected
    assert result.metadata.rows_removed == len(values) - len(set(values))
    repeated = clean(result.cleaned_dataframe, operation("remove_duplicates", keep=keep))
    assert_frame_equal(repeated.cleaned_dataframe, result.cleaned_dataframe)
    assert repeated.metadata.rows_removed == 0


def test_duplicate_uses_whole_row_and_preserves_index() -> None:
    frame = pd.DataFrame({"id": [1, 1, 1], "value": [1, 2, 1]}, index=[9, 9, 8])
    result = clean(frame, operation("remove_duplicates"))
    assert result.cleaned_dataframe.index.tolist() == [9, 9]
    assert result.cleaned_dataframe["value"].tolist() == [1, 2]
    assert result.metadata.audit_log[0].columns_affected == ("id", "value")


def test_native_conversion_preserves_precision_or_rejects() -> None:
    simple = pd.DataFrame({"value": pd.Series([1, None, 2], dtype=object)})
    result = clean(simple, operation("convert_numeric_like"))
    assert str(result.cleaned_dataframe["value"].dtype) == "Int64"
    frame = pd.DataFrame({"value": pd.Series([2**53 + 1, 1.5], dtype=object)})
    with pytest.raises(CleaningError, match="precision"):
        clean(frame, operation("convert_numeric_like"))
    coerced = clean(frame, operation("convert_numeric_like", errors="coerce"))
    assert coerced.cleaned_dataframe["value"].isna().tolist() == [True, False]
    assert coerced.metadata.audit_log[0].details["rejected_count"] == 1


@pytest.mark.parametrize("rows", [0, 3])
def test_zero_column_duplicates(rows: int) -> None:
    result = clean(pd.DataFrame(index=range(rows)), operation("remove_duplicates"))
    assert len(result.cleaned_dataframe) == min(rows, 1)


def test_explicit_drop_rules_and_no_automatic_cleaning() -> None:
    frame = pd.DataFrame(
        {
            "null_a": [None, None],
            "null_b": [math.nan, math.nan],
            "number": [1, 1],
            "category": ["constant", "constant"],
            "value": [1, 2],
        }
    )
    assert_frame_equal(clean(frame).cleaned_dataframe, frame)
    result = clean(frame, operation("drop_all_null_columns", columns=["null_a"]))
    assert list(result.cleaned_dataframe) == ["null_b", "number", "category", "value"]
    result = clean(frame, operation("drop_all_null_columns"), operation("drop_constant_columns"))
    assert list(result.cleaned_dataframe) == ["value"]
    assert result.metadata.columns_removed == ("null_a", "null_b", "number", "category")
    assert result.metadata.audit_log[1].details["unique_counts"] == {"number": 1, "category": 1}
    constant_only = clean(frame, operation("drop_constant_columns"))
    assert "null_a" in constant_only.cleaned_dataframe


def test_all_columns_may_be_explicitly_removed_with_warning() -> None:
    result = clean(pd.DataFrame({"a": [None], "b": [None]}), operation("drop_all_null_columns"))
    assert result.cleaned_dataframe.shape == (1, 0)
    assert result.metadata.validation_result.warnings


def test_empty_columns_are_not_vacuously_dropped() -> None:
    frame = pd.DataFrame({"value": pd.Series(dtype=object)})
    result = clean(frame, operation("drop_all_null_columns"), operation("drop_constant_columns"))
    assert_frame_equal(result.cleaned_dataframe, frame)


def test_whitespace_is_only_trimmed_not_semantically_normalized() -> None:
    frame = pd.DataFrame({"value": [" New York ", "New York", "  New York", "NEW  YORK!", 7, None]})
    result = clean(frame, operation("normalize_whitespace"))
    assert result.cleaned_dataframe["value"].tolist() == [
        "New York",
        "New York",
        "New York",
        "NEW  YORK!",
        7,
        None,
    ]
    assert result.metadata.audit_log[0].cells_changed == 2
    again = clean(result.cleaned_dataframe, operation("normalize_whitespace"))
    assert_frame_equal(again.cleaned_dataframe, result.cleaned_dataframe)
    assert again.metadata.audit_log[0].cells_changed == 0


@pytest.mark.parametrize("dtype", ["object", "string", "category"])
def test_missing_tokens_exact_and_configurable(dtype: str) -> None:
    frame = pd.DataFrame(
        {
            "value": pd.Series(
                ["NA", "N/A", " null ", "None", "", " ", "Unknown", "none left", None], dtype=dtype
            )
        }
    )
    result = clean(frame, operation("standardize_missing_values"))
    assert result.cleaned_dataframe["value"].isna().sum() == 7
    assert result.cleaned_dataframe["value"].iloc[6:8].tolist() == ["Unknown", "none left"]
    audit = result.metadata.audit_log[0]
    assert audit.rows_affected == 6
    assert audit.before_missing == 1 and audit.after_missing == 7
    custom = clean(frame, operation("standardize_missing_values", tokens=["Unknown"], strip=False))
    assert custom.cleaned_dataframe["value"].isna().sum() == 2
    assert custom.cleaned_dataframe["value"].iloc[2] == " null "


@pytest.mark.parametrize("strategy,expected", [("median", 2), ("mean", 11 / 3)])
@pytest.mark.parametrize("dtype", ["object", "Float64", "Int64"])
def test_numeric_imputation(strategy: str, expected: float, dtype: str) -> None:
    frame = pd.DataFrame({"value": pd.Series([1, 2, 8, None], dtype=dtype)})
    result = clean(frame, operation("impute_numeric", strategy=strategy))
    assert result.cleaned_dataframe["value"].iloc[3] == pytest.approx(expected)
    assert result.cleaned_dataframe["value"].iloc[:3].tolist() == [1, 2, 8]
    audit = result.metadata.audit_log[0]
    assert audit.before_missing == 1 and audit.after_missing == 0
    assert audit.details["imputed_count"] == 1
    assert audit.details["imputation_value"] == pytest.approx(expected)


def test_numeric_imputation_defaults_noop_and_large_integer_preservation() -> None:
    frame = pd.DataFrame({"value": pd.Series([2**60 + 1, 2**60 + 3, None], dtype="Int64")})
    result = clean(frame, operation("impute_numeric"))
    assert result.cleaned_dataframe["value"].iloc[0] == 2**60 + 1
    assert result.cleaned_dataframe["value"].iloc[1] == 2**60 + 3
    no_missing = pd.DataFrame({"value": [1, 2, 3]})
    assert_frame_equal(clean(no_missing, operation("impute_numeric")).cleaned_dataframe, no_missing)
    empty = pd.DataFrame({"value": pd.Series(dtype="float64")})
    assert clean(empty, operation("impute_numeric")).metadata.audit_log[0].rows_affected == 0


@pytest.mark.parametrize(
    "values", [[None, None], ["1", "2", None], [True, False, None], [1, math.inf, None]]
)
def test_numeric_imputation_rejects_unsafe_inputs(values: list[object]) -> None:
    frame = pd.DataFrame({"value": values})
    snapshot = frame.copy(deep=True)
    with pytest.raises(CleaningError):
        CleaningPipeline().run(frame, plan(operation("impute_numeric")))
    assert_frame_equal(frame, snapshot)


@pytest.mark.parametrize("dtype", ["object", "string", "category"])
def test_mode_tie_first_appearance_and_no_raw_mode_audit(dtype: str) -> None:
    frame = pd.DataFrame({"value": pd.Series(["private-b", "private-a", None], dtype=dtype)})
    result = clean(frame, operation("impute_categorical"))
    assert result.cleaned_dataframe["value"].iloc[2] == "private-b"
    assert "private-b" not in result.metadata.model_dump_json()
    assert result.metadata.audit_log[0].details["tie_policy"] == "first_appearance"
    assert_frame_equal(
        clean(result.cleaned_dataframe, operation("impute_categorical")).cleaned_dataframe,
        result.cleaned_dataframe,
    )


def test_mode_constant_category_and_undefined_mode() -> None:
    result = clean(pd.DataFrame({"value": ["a", None, "a"]}), operation("impute_categorical"))
    assert result.cleaned_dataframe["value"].tolist() == ["a", "a", "a"]
    with pytest.raises(CleaningError, match="undefined"):
        CleaningPipeline().run(
            pd.DataFrame({"value": [None, None]}), plan(operation("impute_categorical"))
        )


def test_numeric_conversion_missing_precision_and_coercion() -> None:
    frame = pd.DataFrame({"value": ["100", "250.5", None, "1000"]})
    result = clean(frame, operation("convert_numeric_like"))
    assert pd.api.types.is_numeric_dtype(result.cleaned_dataframe["value"].dtype)
    assert result.cleaned_dataframe["value"].iloc[:2].tolist() == [100, 250.5]
    assert result.cleaned_dataframe["value"].isna().sum() == 1
    large = pd.DataFrame({"value": [str(2**60 + 1), None]})
    assert (
        clean(large, operation("convert_numeric_like")).cleaned_dataframe["value"].iloc[0]
        == 2**60 + 1
    )
    invalid = pd.DataFrame({"value": ["100", "private-invalid", "1e999", None]})
    with pytest.raises(CleaningError, match="rejected 2"):
        CleaningPipeline().run(invalid, plan(operation("convert_numeric_like")))
    coerced = clean(invalid, operation("convert_numeric_like", errors="coerce"))
    assert coerced.cleaned_dataframe["value"].isna().sum() == 3
    assert coerced.metadata.audit_log[0].details["rejected_count"] == 2
    assert "private-invalid" not in coerced.metadata.model_dump_json()


def test_numeric_conversion_rejects_integral_precision_loss() -> None:
    frame = pd.DataFrame({"value": [str(2**80 + 1), "1.5"]})
    with pytest.raises(CleaningError, match="rejected"):
        CleaningPipeline().run(frame, plan(operation("convert_numeric_like")))


def test_datetime_conversion_strict_shape_and_errors() -> None:
    frame = pd.DataFrame({"value": ["2025-01-01", "2025-02-30", "01/02/2025", None]})
    with pytest.raises(CleaningError, match="rejected 2"):
        CleaningPipeline().run(frame, plan(operation("convert_datetime")))
    result = clean(frame, operation("convert_datetime", errors="coerce"))
    assert pd.api.types.is_datetime64_any_dtype(result.cleaned_dataframe["value"].dtype)
    assert result.cleaned_dataframe["value"].iloc[0] == pd.Timestamp("2025-01-01")
    assert result.cleaned_dataframe["value"].isna().sum() == 3
    assert result.metadata.audit_log[0].details["coerced_to_missing"] == 2


def test_datetime_native_and_timezone_conversion() -> None:
    native = pd.DataFrame({"value": [datetime(2025, 1, 1), None]})
    result = clean(native, operation("convert_datetime"))
    assert result.cleaned_dataframe["value"].iloc[0] == datetime(2025, 1, 1)
    aware = pd.DataFrame({"value": ["2025-01-01T12:00:00+02:00", "2025-01-01T10:00:00Z"]})
    result = clean(aware, operation("convert_datetime", format="%Y-%m-%dT%H:%M:%S%z", utc=True))
    assert result.cleaned_dataframe["value"].iloc[0] == result.cleaned_dataframe["value"].iloc[1]
    assert str(result.cleaned_dataframe["value"].dt.tz) == "UTC"


@pytest.mark.parametrize(
    "values,count",
    [
        ([1.0, math.inf], 1),
        ([1.0, -math.inf], 1),
        ([math.inf, -math.inf, None], 2),
        ([1.0, 2.0], 0),
    ],
)
def test_infinity_replacement(values: list[float | None], count: int) -> None:
    result = clean(pd.DataFrame({"value": values}), operation("handle_infinity"))
    assert result.metadata.audit_log[0].rows_affected == count
    assert not result.cleaned_dataframe["value"].isin([math.inf, -math.inf]).any()


@pytest.mark.parametrize("kind", ["clip_outliers", "remove_outlier_rows"])
@pytest.mark.parametrize("extremes", [[], [1000], [1000, 2000]])
def test_outlier_treatment(kind: str, extremes: list[int]) -> None:
    values: list[int | None] = list(range(20)) + extremes + [None]
    result = clean(pd.DataFrame({"value": values}), operation(kind))
    audit = result.metadata.audit_log[0]
    assert audit.details["outlier_count"] == len(extremes)
    assert result.cleaned_dataframe["value"].isna().sum() == 1
    if kind == "remove_outlier_rows":
        assert result.metadata.rows_removed == len(extremes)
    else:
        assert len(result.cleaned_dataframe) == len(values)
        upper = audit.details["upper_fence"]
        assert isinstance(upper, float)
        assert result.cleaned_dataframe["value"].max() <= upper


@pytest.mark.parametrize(
    "values", [[1] * 10, [1, 2, 3], [1, 2, 3, 4, math.inf], [True, False, True, False]]
)
@pytest.mark.parametrize("kind", ["clip_outliers", "remove_outlier_rows"])
def test_outliers_reject_unsafe_or_undefined_inputs(values: list[object], kind: str) -> None:
    with pytest.raises(CleaningError):
        CleaningPipeline().run(pd.DataFrame({"value": values}), plan(operation(kind)))


def test_identifiers_protected_unless_explicitly_overridden() -> None:
    frame = pd.DataFrame({"customer_id": [1, 2, 3, 4, 5, 1000]})
    with pytest.raises(CleaningError, match="allow_identifier"):
        CleaningPipeline().run(frame, plan(operation("clip_outliers", "customer_id")))
    result = clean(frame, operation("clip_outliers", "customer_id", allow_identifier=True))
    assert result.metadata.audit_log[0].rows_affected == 1


def test_operation_order_failure_prefix_and_no_partial_commit() -> None:
    frame = pd.DataFrame({"value": [" 1 ", "NA", "3"]})
    good = plan(
        operation("normalize_whitespace"),
        operation("standardize_missing_values"),
        operation("convert_numeric_like"),
        operation("impute_numeric"),
    )
    result = CleaningPipeline().run(frame, good)
    assert result.cleaned_dataframe["value"].tolist() == [1, 2, 3]
    assert [record.operation_id for record in result.metadata.audit_log] == [
        "step-0",
        "step-1",
        "step-2",
        "step-3",
    ]
    bad = plan(operation("normalize_whitespace"), operation("convert_numeric_like"))
    before = frame.copy(deep=True)
    with pytest.raises(CleaningError) as caught:
        CleaningPipeline().run(frame, bad)
    assert caught.value.operation_id == "step-1"
    assert len(caught.value.audit_log) == 1
    assert_frame_equal(frame, before)


@pytest.mark.parametrize(
    "spec",
    [
        operation("unknown"),
        operation("impute_numeric", strategy="mode"),
        operation("handle_infinity", policy="clip"),
        operation("remove_duplicates", subset=["id"]),
        operation("convert_numeric_like", errors="ignore"),
        operation("drop_constant_columns", columns=[]),
    ],
)
def test_invalid_specifications_rejected(spec: dict[str, JsonValue]) -> None:
    with pytest.raises(ValidationError):
        plan(spec)


def test_invalid_column_and_duplicate_operation_ids() -> None:
    with pytest.raises(InvalidColumn):
        CleaningPipeline().run(pd.DataFrame({"a": [1]}), plan(operation("normalize_whitespace")))
    with pytest.raises(InvalidColumn):
        CleaningPipeline().run(
            pd.DataFrame({"a": [1]}), plan(operation("drop_all_null_columns", columns=["missing"]))
        )
    spec = {**operation("remove_duplicates"), "operation_id": "same"}
    with pytest.raises(ValidationError):
        CleaningPlan.model_validate({"operations": [spec, spec]})


def test_postcondition_validator_detects_corruption() -> None:
    before = pd.DataFrame({"value": [1.0, None], "protected": [10, 20]})
    spec = plan(operation("impute_numeric")).operations[0]
    after = pd.DataFrame({"value": [1.0, 1.0], "protected": [99, 20]})
    with pytest.raises(CleaningValidationError, match="untargeted"):
        validate_step(before, after, spec, before["value"].isna(), (), None, 0)
    with pytest.raises(CleaningValidationError):
        validate_step(before, after.iloc[:0], spec, before["value"].isna(), (), [], 0)


def test_standalone_operation_and_pipeline_outputs_are_isolated() -> None:
    frame = pd.DataFrame({"value": [" a ", "b", None]}, index=[5, 5, 9])
    frame.attrs["source"] = {"tag": "original"}
    before = frame.copy(deep=True)
    specs = plan(operation("normalize_whitespace"), operation("impute_categorical"))
    direct = apply_operation(frame, specs.operations[0])
    assert_frame_equal(frame, before)
    first = CleaningPipeline().run(frame, specs)
    second = CleaningPipeline().run(frame, specs)
    assert_frame_equal(first.cleaned_dataframe, second.cleaned_dataframe)
    assert first.metadata.model_dump_json() == second.metadata.model_dump_json()
    assert_frame_equal(frame, before)
    first.cleaned_dataframe.iloc[0, 0] = "changed"
    direct.dataframe.iloc[0, 0] = "changed too"
    assert_frame_equal(frame, before)


def test_nested_mutable_cells_are_rejected() -> None:
    with pytest.raises(CleaningError, match="Nested"):
        CleaningPipeline().run(pd.DataFrame({"value": [[1, 2]]}), plan())
