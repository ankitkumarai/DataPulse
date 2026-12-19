"""Explicit transformation dispatch; every call returns a new frame and an audit."""

import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import pandas as pd
from pandas.api.types import infer_dtype, is_datetime64_any_dtype
from pydantic import JsonValue

from backend.app.cleaning.errors import InvalidCleaningOperation, InvalidColumn
from backend.app.cleaning.models import (
    AuditRecord,
    ColumnOperation,
    ConvertDatetime,
    ConvertNumeric,
    DropColumns,
    HandleInfinity,
    HandleOutliers,
    ImputeCategorical,
    ImputeNumeric,
    NormalizeWhitespace,
    OperationSpec,
    RemoveDuplicates,
    StandardizeMissing,
)
from backend.app.cleaning.validators import validate_input, validate_step
from backend.app.profiling.models import ProfileOptions
from backend.app.profiling.statistics import numeric_statistics
from backend.app.profiling.type_inference import NUMERIC_PATTERN, infer_semantic_type

DATETIME_PATTERNS = {
    "%Y-%m-%d": r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
    "%Y-%m-%d %H:%M:%S": r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}",
    "%Y-%m-%dT%H:%M:%S": r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}",
    "%Y-%m-%dT%H:%M:%S%z": (
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:Z|[+-][0-9]{2}:[0-9]{2})"
    ),
}


@dataclass(frozen=True)
class AppliedOperation:
    dataframe: pd.DataFrame
    audit: AuditRecord


def _numeric(series: pd.Series, *, allow_infinity: bool = False) -> None:
    values = series.dropna()
    inference = infer_semantic_type(series, values, int(values.nunique()), ProfileOptions())
    if not inference.native_numeric or isinstance(series.dtype, pd.CategoricalDtype):
        raise InvalidCleaningOperation(
            "This operation requires native real numeric values, not text or booleans."
        )
    if not allow_infinity and series.isin([math.inf, -math.inf]).any():
        raise InvalidCleaningOperation("Handle infinity explicitly before this operation.")


def _strings(series: pd.Series) -> pd.Series:
    # Native numeric values in mixed object columns must never become strings.
    mask = series.map(lambda value: isinstance(value, str)).astype(bool)
    return series.astype(object).where(mask, None).astype("string")


def _numeric_conversion(series: pd.Series, policy: str) -> tuple[pd.Series, int]:
    non_null = series.dropna()
    if len(non_null) and infer_dtype(non_null) in {"integer", "floating", "mixed-integer-float"}:
        _numeric(series)
        # Conversion of native values is explicit but must not round existing large integers.
        converted_native = series.convert_dtypes()
        unsafe = pd.Series(
            [
                False if pd.isna(old) else Decimal(str(old)) != Decimal(str(new))
                for old, new in zip(series, converted_native, strict=True)
            ],
            index=series.index,
            dtype=bool,
        )
        rejected_native = int(unsafe.sum())
        if rejected_native and policy == "raise":
            raise InvalidCleaningOperation("Numeric conversion would lose native value precision.")
        return converted_native.mask(unsafe, pd.NA), rejected_native
    text = _strings(series)
    lexical = text.str.fullmatch(NUMERIC_PATTERN.pattern, na=False)
    converted = pd.to_numeric(text.where(lexical, pd.NA), errors="coerce")
    bad = series.notna() & (~lexical | converted.isna() | converted.isin([math.inf, -math.inf]))
    # pandas may fall back to floating point for integers outside signed/unsigned
    # ranges. Detect loss of integral value instead of silently rounding identifiers.
    precision_bad: list[bool] = []
    for original, value in zip(text, converted, strict=True):
        if pd.isna(original) or pd.isna(value) or not math.isfinite(float(value)):
            precision_bad.append(False)
        else:
            number = Decimal(str(original)) if NUMERIC_PATTERN.fullmatch(str(original)) else None
            precision_bad.append(
                number is not None
                and number == number.to_integral_value()
                and int(number) != int(value)
            )
    bad = bad | pd.Series(precision_bad, index=series.index)
    rejected = int(bad.sum())
    if rejected and policy == "raise":
        raise InvalidCleaningOperation(
            f"Numeric conversion rejected {rejected} non-null values; no result was committed."
        )
    return converted.mask(bad, pd.NA), rejected


def _datetime_conversion(series: pd.Series, spec: ConvertDatetime) -> tuple[pd.Series, int]:
    if is_datetime64_any_dtype(series.dtype):
        return pd.to_datetime(series, utc=spec.parameters.utc), 0
    text = _strings(series)
    valid = text.str.fullmatch(DATETIME_PATTERNS[spec.parameters.format], na=False)
    native = series.map(lambda value: isinstance(value, (pd.Timestamp, datetime, date)))
    candidate = series.where(valid | native, None)
    result = pd.to_datetime(
        candidate, format=spec.parameters.format, errors="coerce", utc=spec.parameters.utc
    )
    rejected = int((series.notna() & result.isna()).sum())
    if rejected and spec.parameters.errors == "raise":
        raise InvalidCleaningOperation(
            f"Datetime conversion rejected {rejected} non-null values; no result was committed."
        )
    return result, rejected


def apply_operation(frame: pd.DataFrame, spec: OperationSpec) -> AppliedOperation:
    """Apply one validated specification without mutating the caller's DataFrame."""
    validate_input(frame)
    if isinstance(spec, ColumnOperation) and spec.column_name not in frame:
        raise InvalidColumn()
    if isinstance(spec, DropColumns) and spec.parameters.columns is not None:
        if any(name not in frame for name in spec.parameters.columns):
            raise InvalidColumn()
    result = frame.copy(deep=True)
    changed = pd.Series(False, index=frame.index, dtype=bool)
    removed: tuple[str, ...] = ()
    retained: list[int] | None = None
    details: dict[str, JsonValue] = {}
    rejected = 0
    bounds: tuple[float, float] | None = None
    target = spec.column_name if isinstance(spec, ColumnOperation) else None
    try:
        if isinstance(spec, RemoveDuplicates):
            if len(frame.columns):
                changed = frame.duplicated(keep=spec.parameters.keep)
                result = result.drop_duplicates(keep=spec.parameters.keep)
            else:
                position = 0 if spec.parameters.keep == "first" else max(len(frame) - 1, 0)
                changed = pd.Series([i != position for i in range(len(frame))], index=frame.index)
                result = result.iloc[[position]] if len(frame) else result
            retained = [i for i, flag in enumerate(changed) if not flag]
            details["duplicate_rows_removed"] = int(changed.sum())
        elif isinstance(spec, DropColumns):
            candidates = (
                spec.parameters.columns
                if spec.parameters.columns is not None
                else tuple(frame.columns)
            )
            removed = tuple(
                name
                for name in candidates
                if (
                    len(frame) > 0 and bool(frame[name].isna().all())
                    if spec.operation_type == "drop_all_null_columns"
                    else frame[name].nunique(dropna=True) == 1
                )
            )
            details["unique_counts"] = {
                name: int(frame[name].nunique(dropna=True)) for name in removed
            }
            result = result.drop(columns=list(removed))
            if removed:
                changed[:] = True
        else:
            assert isinstance(spec, ColumnOperation)
            name = spec.column_name
            series = frame[name]
            if isinstance(spec, NormalizeWhitespace):
                text = _strings(series)
                stripped = text.str.strip()
                changed = (text.notna() & text.ne(stripped)).fillna(False).astype(bool)
                if changed.any():
                    result[name] = series.astype(object).mask(changed, stripped)
            elif isinstance(spec, StandardizeMissing):
                text = _strings(series)
                comparison = text.str.strip() if spec.parameters.strip else text
                tokens = (
                    tuple(token.strip() for token in spec.parameters.tokens)
                    if spec.parameters.strip
                    else spec.parameters.tokens
                )
                changed = (series.notna() & comparison.isin(tokens)).astype(bool)
                details["values_recognized"] = [
                    token for token in dict.fromkeys(tokens) if comparison[changed].eq(token).any()
                ]
                if changed.any():
                    result[name] = series.mask(changed, pd.NA)
            elif isinstance(spec, ImputeNumeric):
                _numeric(series)
                changed = series.isna()
                details["imputation_value"] = None
                if changed.any():
                    stats = numeric_statistics(series.dropna())
                    value = stats.median if spec.parameters.strategy == "median" else stats.mean
                    if value is None or stats.unrepresentable_count:
                        raise InvalidCleaningOperation(
                            "Numeric imputation has no safe finite statistic."
                        )
                    details["imputation_value"] = value
                    result[name] = series.astype(object).mask(changed, value)
                details["imputed_count"] = int(changed.sum())
            elif isinstance(spec, ImputeCategorical):
                non_null = series.dropna()
                if len(non_null) and infer_dtype(non_null) not in {
                    "string",
                    "unicode",
                    "boolean",
                    "categorical",
                }:
                    raise InvalidCleaningOperation(
                        "Categorical imputation requires category, boolean, or text values."
                    )
                changed = series.isna()
                if changed.any():
                    if non_null.empty:
                        raise InvalidCleaningOperation("Mode is undefined for an all-null column.")
                    counts = non_null.value_counts(sort=False)
                    highest = int(counts.max())
                    value = next(value for value in non_null.unique() if counts[value] == highest)
                    result[name] = series.fillna(value)
                details.update(imputed_count=int(changed.sum()), tie_policy="first_appearance")
            elif isinstance(spec, ConvertNumeric):
                result[name], rejected = _numeric_conversion(series, spec.parameters.errors)
                changed = series.notna()
                details.update(
                    converted_count=int(changed.sum()) - rejected,
                    rejected_count=rejected,
                    coerced_to_missing=rejected,
                )
            elif isinstance(spec, ConvertDatetime):
                result[name], rejected = _datetime_conversion(series, spec)
                changed = series.notna()
                details.update(
                    converted_count=int(changed.sum()) - rejected,
                    rejected_count=rejected,
                    coerced_to_missing=rejected,
                )
            elif isinstance(spec, HandleInfinity):
                _numeric(series, allow_infinity=True)
                positive, negative = series.eq(math.inf), series.eq(-math.inf)
                changed = (positive | negative).fillna(False).astype(bool)
                if changed.any():
                    result[name] = series.mask(changed, pd.NA)
                details.update(
                    positive_infinity_count=int(positive.sum()),
                    negative_infinity_count=int(negative.sum()),
                )
            elif isinstance(spec, HandleOutliers):
                _numeric(series)
                non_null = series.dropna()
                inference = infer_semantic_type(
                    series, non_null, int(non_null.nunique()), ProfileOptions()
                )
                if not spec.parameters.allow_identifier and (
                    inference.semantic_type == "identifier"
                    or "name" in inference.identifier_signals
                ):
                    raise InvalidCleaningOperation(
                        "Outlier treatment on identifier-like columns requires "
                        "allow_identifier=true."
                    )
                stats = numeric_statistics(non_null)
                if stats.unrepresentable_count:
                    raise InvalidCleaningOperation(
                        "Outlier treatment cannot safely represent all numeric values."
                    )
                fences = stats.outliers
                if fences is None or fences.status != "assessed":
                    raise InvalidCleaningOperation(
                        "Outlier treatment requires at least four finite values "
                        "and positive, representable IQR fences."
                    )
                assert fences.lower_fence is not None and fences.upper_fence is not None
                lower, upper = fences.lower_fence, fences.upper_fence
                bounds = (lower, upper)
                changed = ((series < lower) | (series > upper)).fillna(False).astype(bool)
                details.update(
                    lower_fence=lower, upper_fence=upper, outlier_count=int(changed.sum())
                )
                if spec.operation_type == "remove_outlier_rows":
                    retained = [i for i, flag in enumerate(changed) if not flag]
                    result = result.iloc[retained].copy(deep=True)
                elif changed.any():
                    # Assign only affected cells, preserving all other native values exactly.
                    result[name] = (
                        series.astype(object)
                        .mask(series.lt(lower).fillna(False), lower)
                        .mask(series.gt(upper).fillna(False), upper)
                    )
            else:
                raise InvalidCleaningOperation("Unsupported cleaning operation.")
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidCleaningOperation(
            "Operation is incompatible with the column dtype or value range."
        ) from exc
    validation = validate_step(frame, result, spec, changed, removed, retained, rejected, bounds)
    affected = int(changed.sum())
    affected_columns = (
        removed
        if removed
        else tuple(frame.columns)
        if retained is not None and affected
        else ((target,) if target is not None and affected else ())
    )
    before_missing = (
        int(frame[target].isna().sum()) if target is not None else int(frame.isna().sum().sum())
    )
    after_missing = (
        int(result[target].isna().sum()) if target is not None else int(result.isna().sum().sum())
    )
    row_loss = len(frame) - len(result)
    cells = (
        affected * len(removed)
        if removed
        else affected * len(frame.columns)
        if retained is not None
        else affected
    )
    return AppliedOperation(
        result,
        AuditRecord(
            operation_id=spec.operation_id,
            operation_type=spec.operation_type,
            column_name=target,
            parameters=spec.parameters.model_dump(mode="json"),
            reason=spec.reason,
            rows_before=len(frame),
            rows_after=len(result),
            columns_before=len(frame.columns),
            columns_after=len(result.columns),
            rows_affected=affected,
            cells_changed=cells,
            rows_removed=row_loss,
            percentage_removed=100 * row_loss / len(frame) if len(frame) else 0,
            columns_affected=affected_columns,
            columns_removed=removed,
            before_missing=before_missing,
            after_missing=after_missing,
            dtype_before={name: str(frame[name].dtype) for name in frame.columns},
            dtype_after={name: str(result[name].dtype) for name in result.columns},
            details=details,
            validation=validation,
        ),
    )
