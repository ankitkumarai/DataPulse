"""Conservative semantic rules; inspection never assigns to the source Series."""

import re
from dataclasses import dataclass
from datetime import datetime

import pandas as pd
from pandas.api.types import (
    infer_dtype,
    is_bool_dtype,
    is_complex_dtype,
    is_datetime64_any_dtype,
    is_numeric_dtype,
)

from backend.app.profiling.models import ProfileOptions, SemanticType

NUMERIC_PATTERN = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
DATE_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?"
)
UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
IDENTIFIER_NAME_TOKENS = frozenset({"id", "identifier", "uuid", "code", "key"})
TEXT_NAME_TOKENS = frozenset(
    {"description", "comment", "comments", "review", "address", "email", "notes", "message", "body"}
)
NATIVE_NUMERIC_TYPES = frozenset({"integer", "floating", "mixed-integer-float", "decimal"})


@dataclass(frozen=True)
class TypeInference:
    semantic_type: SemanticType
    inferred_dtype: str
    numeric_like: bool
    native_numeric: bool
    reasons: tuple[str, ...]
    identifier_signals: tuple[str, ...]


def _name_tokens(name: str) -> set[str]:
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return set(re.split(r"[^a-z0-9]+", separated.lower()))


def _iso_dates(values: list[str]) -> bool:
    if not all(DATE_PATTERN.fullmatch(value) for value in values):
        return False
    try:
        parsed = [datetime.fromisoformat(value) for value in values]
    except ValueError:
        return False
    return len({value.tzinfo is not None for value in parsed}) == 1


def infer_semantic_type(
    series: pd.Series,
    non_null: pd.Series,
    unique_count: int,
    options: ProfileOptions,
) -> TypeInference:
    inferred = infer_dtype(non_null, skipna=True)
    tokens = _name_tokens(str(series.name))
    count = len(non_null)
    native_numeric = (
        not is_bool_dtype(series.dtype)
        and not is_complex_dtype(series.dtype)
        and (is_numeric_dtype(series.dtype) or inferred in NATIVE_NUMERIC_TYPES)
    )
    strings = [value for value in non_null if isinstance(value, str)]
    all_strings = count > 0 and len(strings) == count
    numeric_like = all_strings and all(NUMERIC_PATTERN.fullmatch(value) for value in strings)
    signals: list[str] = []
    if tokens & IDENTIFIER_NAME_TOKENS:
        signals.append("name")
    if count and unique_count / count >= options.identifier_min_unique_ratio:
        signals.append("high_uniqueness")
    if all_strings and all(UUID_PATTERN.fullmatch(value) for value in strings):
        signals.append("uuid_pattern")
    if inferred == "integer" and count >= options.identifier_min_non_null:
        integers = [int(value) for value in non_null]
        steps = [right - left for left, right in zip(integers, integers[1:], strict=False)]
        if all(step == 1 for step in steps) or all(step == -1 for step in steps):
            signals.append("integer_sequence")

    def result(kind: SemanticType, reason: str) -> TypeInference:
        return TypeInference(
            kind, inferred, bool(numeric_like), bool(native_numeric), (reason,), tuple(signals)
        )

    if not count:
        if is_bool_dtype(series.dtype):
            return result("boolean", "empty_or_all_null_boolean_dtype")
        if is_datetime64_any_dtype(series.dtype):
            return result("datetime", "empty_or_all_null_datetime_dtype")
        if native_numeric:
            return result("numeric", "empty_or_all_null_numeric_dtype")
        return result("unknown", "no_non_null_evidence")
    if is_bool_dtype(series.dtype) or inferred == "boolean":
        return result("boolean", "native_boolean_values")
    if all_strings:
        normalized = {value.strip().lower() for value in strings}
        if normalized <= {"true", "false"} or normalized <= {"yes", "no"}:
            return result("boolean", "consistent_boolean_text_family")
    if is_datetime64_any_dtype(series.dtype) or inferred in {"datetime", "datetime64", "date"}:
        return result("datetime", "native_datetime_values")
    # Text-name and long-text evidence protects prose and contacts from identifier/category rules.
    if all_strings and (
        tokens & TEXT_NAME_TOKENS or max(map(len, strings)) >= options.text_length_threshold
    ):
        return result("text", "text_name_or_long_string")
    if (
        count >= options.identifier_min_non_null
        and (native_numeric or all_strings)
        and count / len(series) >= options.identifier_min_non_null_ratio
        and "high_uniqueness" in signals
        and ("name" in signals or "uuid_pattern" in signals)
    ):
        return result("identifier", "high_uniqueness_and_name_or_uuid_with_sufficient_coverage")
    if isinstance(series.dtype, pd.CategoricalDtype):
        return result("categorical", "explicit_categorical_dtype")
    if native_numeric:
        return result("numeric", "native_numeric_values")
    if all_strings and _iso_dates(strings):
        return result("datetime_candidate", "all_non_null_strings_are_valid_unambiguous_iso_dates")
    if numeric_like:
        return result("text", "numeric_text_not_coerced")
    if all_strings:
        if (
            unique_count <= options.categorical_max_unique
            or unique_count / count <= options.categorical_max_ratio
        ):
            return result("categorical", "low_string_cardinality")
        return result("text", "high_string_cardinality")
    return result("unknown", "mixed_or_unsupported_scalar_values")
