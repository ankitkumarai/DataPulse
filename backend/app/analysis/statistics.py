"""Additional metrics over temporary arrays; base metrics come from profiling."""

import math

import numpy as np
import pandas as pd

from backend.app.analysis.models import TextAnalysis
from backend.app.profiling.models import ColumnProfile


def finite_value(value: float) -> float | None:
    return value if math.isfinite(value) else None


def numeric_array(series: pd.Series) -> pd.Series:
    """Call only for native numerics with no profiler representation failures."""
    values = series.to_numpy(dtype="float64", na_value=np.nan, copy=True)
    values[~np.isfinite(values)] = np.nan
    # Positional index avoids alignment surprises when source indexes are duplicated.
    return pd.Series(values, dtype="float64")


def extra_quantiles(values: pd.Series) -> dict[str, float | None]:
    levels = {"p01": 0.01, "p05": 0.05, "p95": 0.95, "p99": 0.99}
    finite = values.dropna()
    if finite.empty:
        return dict.fromkeys(levels)
    scale = float(finite.abs().max()) or 1.0
    quantiles = (finite / scale).quantile(list(levels.values()), interpolation="linear")
    return {
        name: finite_value(float(quantiles.loc[level]) * scale) for name, level in levels.items()
    }


def text_analysis(series: pd.Series, column: ColumnProfile) -> TextAnalysis:
    values = series.dropna()
    lengths = values.str.len()
    stats = column.text_statistics
    return TextAnalysis(
        column_name=column.column_name,
        non_null_count=column.non_null_count,
        missing_count=column.missing_count,
        unique_count=column.unique_count,
        min_length=stats.minimum_length if stats else None,
        max_length=stats.maximum_length if stats else None,
        mean_length=stats.average_length if stats else None,
        median_length=float(lengths.median()) if len(lengths) else None,
        empty_string_count=int(values.eq("").sum()),
        whitespace_only_count=int((lengths.gt(0) & values.str.strip().eq("")).sum()),
    )
