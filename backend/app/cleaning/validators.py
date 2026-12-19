"""Independent structural, preservation, and operation postcondition checks."""

import math

import pandas as pd
from pandas.api.types import is_datetime64_any_dtype, is_numeric_dtype, is_scalar

from backend.app.cleaning.errors import CleaningValidationError, InvalidCleaningOperation
from backend.app.cleaning.models import (
    CleaningValidationResult,
    ColumnOperation,
    ConvertDatetime,
    ConvertNumeric,
    DropColumns,
    HandleInfinity,
    HandleOutliers,
    ImputeCategorical,
    ImputeNumeric,
    OperationSpec,
    RemoveDuplicates,
    ValidationCheck,
)


def validate_input(frame: pd.DataFrame) -> None:
    if not frame.columns.is_unique or any(
        not isinstance(name, str) or not name.strip() for name in frame.columns
    ):
        raise InvalidCleaningOperation("Cleaning requires unique non-blank text column names.")
    if not all(is_scalar(value) for name in frame.columns for value in frame[name]):
        raise InvalidCleaningOperation("Nested or mutable cell objects are not supported.")


def validate_step(
    before: pd.DataFrame,
    after: pd.DataFrame,
    spec: OperationSpec,
    changed: pd.Series,
    removed_columns: tuple[str, ...],
    retained: list[int] | None,
    rejected_count: int,
    bounds: tuple[float, float] | None = None,
) -> CleaningValidationResult:
    expected = before.iloc[retained] if retained is not None else before
    names = [name for name in before.columns if name not in removed_columns]
    checks: dict[str, bool] = {
        "row_count_and_index": after.index.equals(expected.index),
        "column_identity_and_order": list(after.columns) == names,
        "no_new_rows": len(after) <= len(before),
        "no_unexpected_empty_rows": not (len(before) > 0 and len(after) == 0),
    }
    # Empty inputs remain legitimate; only removal of previously existing rows is guarded.
    if len(before) == 0:
        checks["no_unexpected_empty_rows"] = True
    target = spec.column_name if isinstance(spec, ColumnOperation) else None
    untouched = [name for name in names if name != target]
    checks["untargeted_values_and_dtypes"] = all(name in after for name in untouched) and expected[
        untouched
    ].equals(after[untouched])
    if isinstance(spec, DropColumns):
        checks["drop_only_eligible_columns"] = all(
            (len(before) > 0 and before[name].isna().all())
            if spec.operation_type == "drop_all_null_columns"
            else before[name].nunique(dropna=True) == 1
            for name in removed_columns
        )
    if isinstance(spec, RemoveDuplicates):
        checks["exact_duplicate_postcondition"] = (
            after.equals(before.drop_duplicates(keep=spec.parameters.keep))
            if len(before.columns)
            else len(after) == min(len(before), 1)
        )
    if target is not None and target in after and retained is None:
        # Dtype promotion may be necessary for an explicit column transformation;
        # compare unaffected scalar values separately from the recorded dtype change.
        left, right = before[target][~changed], after[target][~changed]
        same_missing = left.isna().equals(right.isna())
        checks["unchanged_cells_preserved"] = same_missing and bool(
            left[left.notna()].astype(object).eq(right[right.notna()].astype(object)).all()
        )
        old_missing = int(before[target].isna().sum())
        new_missing = int(after[target].isna().sum())
        if isinstance(spec, (ImputeNumeric, ImputeCategorical)):
            checks["imputation_missingness"] = new_missing == 0
        elif isinstance(spec, (ConvertNumeric, ConvertDatetime)):
            checks["conversion_missingness"] = new_missing == old_missing + rejected_count
            checks["conversion_dtype"] = (
                bool(is_numeric_dtype(after[target].dtype))
                if isinstance(spec, ConvertNumeric)
                else bool(is_datetime64_any_dtype(after[target].dtype))
            )
        elif isinstance(spec, HandleInfinity):
            checks["infinity_removed"] = not bool(after[target].isin([math.inf, -math.inf]).any())
            checks["infinity_missingness"] = new_missing == old_missing + int(changed.sum())
        elif spec.operation_type == "standardize_missing_values":
            checks["standardization_missingness"] = new_missing == old_missing + int(changed.sum())
        else:
            checks["missingness_preserved"] = new_missing == old_missing
    if isinstance(spec, HandleOutliers) and retained is not None:
        checks["row_removal_preserves_values"] = after.equals(expected)
    if isinstance(spec, HandleOutliers) and bounds is not None and target in after:
        lower, upper = bounds
        checks["requested_fences_satisfied"] = not bool(
            ((after[target] < lower) | (after[target] > upper)).fillna(False).any()
        )
    failed = tuple(name for name, passed in checks.items() if not passed)
    if failed:
        raise CleaningValidationError("Postcondition checks failed: " + ", ".join(failed))
    return CleaningValidationResult(
        passed=True,
        checks=tuple(ValidationCheck(name=name, passed=value) for name, value in checks.items()),
        warnings=("No columns remain after explicit column removal.",)
        if len(after.columns) == 0
        else (),
    )
