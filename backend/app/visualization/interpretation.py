"""Disclosed, bounded plotting projections; ingestion/profile/Ask types stay unchanged."""

import re

import numpy as np
import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import EDAReport
from backend.app.visualization.models import VisualizationOptions

# No leading-zero codes, separators, currency, whitespace, expressions, or coercion failures.
DECIMAL = re.compile(r"[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


def plotting_projection(
    frame: pd.DataFrame, eda: EDAReport, options: VisualizationOptions
) -> tuple[pd.DataFrame, EDAReport, tuple[str, ...]]:
    converted: dict[str, pd.Series] = {}
    if not options.intelligence.numeric_text_views:
        return frame, eda, ()
    bound = min(eda.options.max_correlation_columns, options.intelligence.max_candidates)
    for name in eda.numeric_text_columns[:bound]:
        series = frame[name]
        values = series.dropna()
        if len(values) < options.minimum_observations or not all(
            isinstance(v, str) and len(v) <= 64 and DECIMAL.fullmatch(v) for v in values
        ):
            continue
        numbers = pd.to_numeric(series, errors="coerce")
        finite = numbers.dropna().to_numpy(dtype=float)
        if (
            len(finite) != len(values)
            or not np.isfinite(finite).all()
            or (np.abs(finite) > 2**53).any()
        ):
            continue
        converted[name] = numbers
    numeric_names = set(converted)
    for name in eda.feature_types.get("datetime_candidate", ())[: max(0, bound - len(converted))]:
        try:
            converted[name] = pd.to_datetime(
                frame[name], format="ISO8601", utc=True, errors="raise"
            )
        except (ValueError, TypeError, OverflowError):
            continue
    if not converted:
        return frame, eda, ()
    # Shallow projection shares all untouched columns (pandas copy-on-write); only selected
    # converted arrays and the bounded supplemental EDA frame allocate numeric storage.
    projected = frame.copy(deep=False)
    for name, series in converted.items():
        projected[name] = series
    names = sorted(set(eda.correlations.columns) | set(converted))[:bound]
    supplemental = EDAEngine(eda.options).analyze(
        projected[names], dataset_id=eda.dataset_id, source=eda.source
    )
    converted_names = numeric_names & set(names)
    merged = eda.model_copy(
        update={
            "numeric_analysis": tuple(
                sorted(
                    (
                        *eda.numeric_analysis,
                        *(
                            n
                            for n in supplemental.numeric_analysis
                            if n.column_name in converted_names
                        ),
                    ),
                    key=lambda n: n.column_name,
                )
            ),
            "datetime_analysis": tuple(
                sorted(
                    (*eda.datetime_analysis, *supplemental.datetime_analysis),
                    key=lambda d: d.column_name,
                )
            ),
            "correlations": supplemental.correlations.model_copy(
                update={
                    "excluded_columns": tuple(
                        e
                        for e in eda.correlations.excluded_columns
                        if e.column_name not in converted_names
                    )
                    + supplemental.correlations.excluded_columns,
                }
            ),
        }
    )
    return projected, merged, tuple(sorted(set(converted) & set(names)))
