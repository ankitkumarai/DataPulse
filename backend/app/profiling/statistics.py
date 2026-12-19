"""Read-only summaries with explicit denominators and finite JSON numbers."""

import math
import warnings
from typing import SupportsFloat, cast

import pandas as pd

from backend.app.profiling.models import (
    CategoricalStatistics,
    CategoryFrequency,
    DatetimeStatistics,
    NumericStatistics,
    OutlierStatistics,
    ProfileOptions,
    TextStatistics,
)

NUMERIC_METRICS = ("mean", "median", "std", "min", "max", "q1", "q3", "iqr", "skewness")
IQR_FENCE_MULTIPLIER = 1.5
MIN_OUTLIER_FINITE_COUNT = 4


def percentage(count: int, denominator: int) -> float:
    return 100.0 * count / denominator if denominator else 0.0


def _outlier_statistics(
    values: pd.Series, scale: float, metrics: dict[str, float | None]
) -> OutlierStatistics:
    count = len(values)
    if count < MIN_OUTLIER_FINITE_COUNT:
        return OutlierStatistics(status="insufficient_data", finite_count=count)
    q1, q3, iqr = metrics["q1"], metrics["q3"], metrics["iqr"]
    if q1 is None or q3 is None or iqr is None:
        return OutlierStatistics(status="unrepresentable_fences", finite_count=count)
    if iqr <= 0:
        return OutlierStatistics(status="zero_iqr", finite_count=count)
    lower, upper = q1 - IQR_FENCE_MULTIPLIER * iqr, q3 + IQR_FENCE_MULTIPLIER * iqr
    if not math.isfinite(lower) or not math.isfinite(upper):
        return OutlierStatistics(status="unrepresentable_fences", finite_count=count)
    # Reuse the existing temporary numeric array: one bounded vectorized comparison.
    outlier_count = int(((values < lower / scale) | (values > upper / scale)).sum())
    return OutlierStatistics(
        status="assessed",
        finite_count=count,
        multiplier=IQR_FENCE_MULTIPLIER,
        lower_fence=lower,
        upper_fence=upper,
        count=outlier_count,
        percentage=percentage(outlier_count, count),
    )


def numeric_statistics(non_null: pd.Series) -> NumericStatistics:
    finite: list[float] = []
    positive_infinity_count = 0
    negative_infinity_count = 0
    unrepresentable_count = 0
    for value in non_null:
        try:
            number = float(cast(SupportsFloat, value))
        except OverflowError:
            unrepresentable_count += 1
            continue
        if value == math.inf:
            positive_infinity_count += 1
        elif value == -math.inf:
            negative_infinity_count += 1
        elif math.isfinite(number):
            finite.append(number)
        else:
            unrepresentable_count += 1
    # Scaling only a temporary numeric array avoids overflow/underflow in moments.
    # No string coercion or assignment back to the input column occurs.
    scale = max((abs(value) for value in finite), default=0.0) or 1.0
    values = pd.Series([value / scale for value in finite], dtype="float64")
    metrics: dict[str, float | None] = dict.fromkeys(NUMERIC_METRICS)
    if finite:
        # Overflow is possible for extreme finite values. Report null, never invalid JSON.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            q1 = float(values.quantile(0.25, interpolation="linear"))
            q3 = float(values.quantile(0.75, interpolation="linear"))
            metrics.update(
                mean=float(values.mean()) * scale,
                median=float(values.median()) * scale,
                std=float(values.std(ddof=1)) * scale if len(finite) >= 2 else None,
                min=min(finite),
                max=max(finite),
                q1=q1 * scale,
                q3=q3 * scale,
                iqr=(q3 - q1) * scale,
                skewness=float(cast(SupportsFloat, values.skew()))
                if len(finite) >= 3 and values.nunique() > 1
                else None,
            )
        metrics = {
            name: value if value is not None and math.isfinite(value) else None
            for name, value in metrics.items()
        }
    return NumericStatistics(
        count=len(non_null),
        finite_count=len(finite),
        positive_infinity_count=positive_infinity_count,
        negative_infinity_count=negative_infinity_count,
        unrepresentable_count=unrepresentable_count,
        mean=metrics["mean"],
        median=metrics["median"],
        std=metrics["std"],
        min=metrics["min"],
        max=metrics["max"],
        q1=metrics["q1"],
        q3=metrics["q3"],
        iqr=metrics["iqr"],
        skewness=metrics["skewness"],
        unavailable_metrics=tuple(name for name, value in metrics.items() if value is None),
        outliers=_outlier_statistics(values, scale, metrics),
    )


def categorical_statistics(non_null: pd.Series, options: ProfileOptions) -> CategoricalStatistics:
    # value_counts(sort=False) preserves appearance order for ordinary Series.
    # Explicitly use appearance order also for categorical dtype and tied counts.
    counts = non_null.value_counts(sort=False, dropna=True)
    entries = [(value, int(counts[value])) for value in non_null.unique()]
    entries.sort(key=lambda item: -item[1])  # Stable: ties retain first appearance.
    categories = tuple(
        CategoryFrequency(
            value=str(value)[: options.category_label_max_length],
            count=count,
            percentage=percentage(count, len(non_null)),
            value_truncated=len(str(value)) > options.category_label_max_length,
        )
        for value, count in entries[: options.top_n]
    )
    if not categories:
        return CategoricalStatistics()
    first = categories[0]
    return CategoricalStatistics(
        mode_is_unique=len(entries) == 1 or entries[0][1] > entries[1][1],
        top_value=first.value,
        top_value_count=first.count,
        top_value_percentage=first.percentage,
        top_value_truncated=first.value_truncated,
        top_categories=categories,
    )


def text_statistics(non_null: pd.Series) -> TextStatistics:
    lengths = [len(value) for value in non_null if isinstance(value, str)]
    if not lengths:
        return TextStatistics()
    return TextStatistics(
        average_length=sum(lengths) / len(lengths),
        minimum_length=min(lengths),
        maximum_length=max(lengths),
    )


def datetime_statistics(non_null: pd.Series, *, is_candidate: bool) -> DatetimeStatistics:
    if non_null.empty:
        return DatetimeStatistics(count=0, is_candidate=is_candidate)
    timestamps = [pd.Timestamp(value) for value in non_null]
    awareness = {timestamp.tzinfo is not None for timestamp in timestamps}
    if len(awareness) > 1:
        return DatetimeStatistics(
            count=len(non_null), is_candidate=is_candidate, warning="mixed_timezone_awareness"
        )
    if True in awareness:
        timestamps = [timestamp.tz_convert("UTC") for timestamp in timestamps]
    minimum, maximum = min(timestamps), max(timestamps)
    warning = None
    try:
        span = float((maximum - minimum) / pd.Timedelta(seconds=1))
    except (OverflowError, pd.errors.OutOfBoundsDatetime, pd.errors.OutOfBoundsTimedelta):
        span = None
        warning = "datetime_range_not_representable"
    return DatetimeStatistics(
        count=len(non_null),
        is_candidate=is_candidate,
        minimum_datetime=minimum.isoformat(),
        maximum_datetime=maximum.isoformat(),
        date_range_seconds=span,
        warning=warning,
    )
