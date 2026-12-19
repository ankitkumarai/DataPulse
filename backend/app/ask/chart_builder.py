"""Bounded, deterministic charts created from validated Ask intents."""

import hashlib
import math

import numpy as np
import pandas as pd
from pydantic import JsonValue

from backend.app.ask.errors import AskError
from backend.app.ask.models import CreateChartIntent
from backend.app.profiling.statistics import numeric_statistics
from backend.app.visualization.models import AnalyticalIntent, ChartSpec, ChartType, Sampling
from backend.app.visualization.serialization import label, plotly_json

MAX_POINTS = 5000
MAX_CATEGORIES = 20


def numeric_series(series: pd.Series) -> pd.Series:
    """Return finite numeric values while preserving the source index."""
    converted = pd.to_numeric(series, errors="coerce")
    return converted.where(np.isfinite(converted), np.nan)


def _positions(size: int, limit: int = MAX_POINTS) -> np.ndarray:
    if size <= limit:
        return np.arange(size, dtype=int)
    return np.linspace(0, size - 1, num=limit, dtype=int)


def _category(value: object) -> str:
    text = str(value)
    if len(text) > 128:
        raise AskError("group_labels", "A category label is too long to chart safely.")
    return text


def _chart_id(intent: CreateChartIntent) -> str:
    digest = hashlib.sha256(intent.model_dump_json().encode()).hexdigest()[:16]
    return f"ask-{digest}"


def build_chart(frame: pd.DataFrame, intent: CreateChartIntent) -> ChartSpec:
    kind = ChartType(intent.chart_type)
    x_name, y_name = intent.x_column, intent.y_column
    warnings: list[str] = []
    evidence: dict[str, JsonValue] = {"source_rows": len(frame)}
    aggregation = intent.aggregation
    sampling = Sampling(population_size=0, sample_size=0)
    layout: dict[str, object] = {}
    if kind == ChartType.HISTOGRAM:
        values = numeric_series(frame[x_name]).dropna()
        if len(values) < 3:
            raise AskError("chart_unavailable", "At least three numeric values are needed.")
        bins = max(5, min(30, int(math.ceil(math.sqrt(len(values))))))
        counts, edges = np.histogram(values.to_numpy(dtype=float), bins=bins)
        centers = ((edges[:-1] + edges[1:]) / 2).tolist()
        widths = np.diff(edges).tolist()
        trace = {
            "type": "bar",
            "x": centers,
            "y": counts.astype(int).tolist(),
            "width": widths,
            "hovertemplate": "%{x}<br>Count: %{y}<extra></extra>",
        }
        title = f"Distribution of {x_name}"
        intent_type = AnalyticalIntent.DISTRIBUTION
        sampling = Sampling(population_size=len(values), sample_size=len(values))
        layout = {
            "xaxis": {"title": {"text": label(x_name, 64)}},
            "yaxis": {"title": {"text": "Count"}},
            "bargap": 0.04,
        }
    elif kind == ChartType.BOX:
        values = numeric_series(frame[x_name]).dropna()
        if len(values) < 3:
            raise AskError("chart_unavailable", "At least three numeric values are needed.")
        stats = numeric_statistics(values)
        if any(value is None for value in (stats.q1, stats.median, stats.q3, stats.min, stats.max)):
            raise AskError("chart_unavailable", "Box statistics are unavailable for this column.")
        trace = {
            "type": "box",
            "name": label(x_name, 64),
            "q1": [stats.q1],
            "median": [stats.median],
            "q3": [stats.q3],
            "lowerfence": [stats.min],
            "upperfence": [stats.max],
            "boxpoints": False,
            "hovertemplate": "%{y}<extra></extra>",
        }
        title = f"Box plot of {x_name}"
        intent_type = AnalyticalIntent.OUTLIER_ANALYSIS
        sampling = Sampling(population_size=len(values), sample_size=len(values))
        layout = {"yaxis": {"title": {"text": label(x_name, 64)}}}
        warnings.append(
            "The box plot summarizes the distribution; it does not label values as errors."
        )
    elif kind == ChartType.SCATTER:
        assert y_name is not None
        paired = pd.DataFrame(
            {"x": numeric_series(frame[x_name]), "y": numeric_series(frame[y_name])}
        ).dropna()
        if len(paired) < 3:
            raise AskError("chart_unavailable", "At least three paired numeric values are needed.")
        positions = _positions(len(paired))
        displayed = paired.iloc[positions]
        trace = {
            "type": "scatter",
            "mode": "markers",
            "x": displayed["x"].astype(float).tolist(),
            "y": displayed["y"].astype(float).tolist(),
            "hovertemplate": "%{x}<br>%{y}<extra></extra>",
        }
        title = f"{y_name} by {x_name}"
        intent_type = AnalyticalIntent.RELATIONSHIP
        sampling = Sampling(
            population_size=len(paired),
            sample_size=len(displayed),
            sampling_applied=len(displayed) < len(paired),
            sampling_method=("evenly_spaced_positions" if len(displayed) < len(paired) else "none"),
        )
        layout = {
            "xaxis": {"title": {"text": label(x_name, 64)}},
            "yaxis": {"title": {"text": label(y_name, 64)}},
        }
        warnings.append("The chart shows association only; it does not establish causality.")
    elif kind in {ChartType.LINE, ChartType.AREA}:
        assert y_name is not None
        y_values = numeric_series(frame[y_name])
        mask = frame[x_name].notna() & y_values.notna()
        paired = pd.DataFrame({"x": frame.loc[mask, x_name], "y": y_values.loc[mask]})
        if len(paired) < 2:
            raise AskError("chart_unavailable", "At least two paired values are needed.")
        positions = _positions(len(paired))
        displayed = paired.iloc[positions]
        x_values = [
            value.isoformat() if isinstance(value, pd.Timestamp) else str(value)
            for value in displayed["x"]
        ]
        trace = {
            "type": "scatter",
            "mode": "lines+markers",
            "x": x_values,
            "y": displayed["y"].astype(float).tolist(),
            "connectgaps": False,
            "hovertemplate": "%{x}<br>%{y}<extra></extra>",
        }
        if kind == ChartType.AREA:
            trace["fill"] = "tozeroy"
        title = f"{y_name} by {x_name}"
        intent_type = AnalyticalIntent.TREND
        sampling = Sampling(
            population_size=len(paired),
            sample_size=len(displayed),
            sampling_applied=len(displayed) < len(paired),
            sampling_method=("evenly_spaced_positions" if len(displayed) < len(paired) else "none"),
        )
        layout = {
            "xaxis": {"title": {"text": label(x_name, 64)}},
            "yaxis": {"title": {"text": label(y_name, 64)}},
        }
        warnings.append("Rows retain their source order; the chart does not infer a forecast.")
    else:
        categories = frame[x_name].dropna().map(_category)
        if y_name is None:
            grouped = categories.value_counts(sort=False).rename("value").reset_index()
            grouped.columns = ["category", "value"]
            grouped = grouped.sort_values(["value", "category"], ascending=[False, True])
            aggregation = "count"
        else:
            temporary = pd.DataFrame(
                {
                    "category": frame[x_name].map(
                        lambda value: _category(value) if pd.notna(value) else None
                    ),
                    "value": numeric_series(frame[y_name]),
                }
            ).dropna()
            if temporary.empty:
                raise AskError(
                    "chart_unavailable", "No valid grouped numeric values are available."
                )
            operation = aggregation or "mean"
            grouped_values = temporary.groupby("category", sort=False, observed=True)["value"]
            grouped = getattr(grouped_values, operation)().reset_index()
            grouped = grouped.sort_values(["value", "category"], ascending=[False, True])
            aggregation = operation
        if grouped.empty:
            raise AskError("chart_unavailable", "No category values are available for this chart.")
        if len(grouped) > MAX_CATEGORIES:
            grouped = grouped.iloc[:MAX_CATEGORIES]
            warnings.append("Only the 20 largest categories are shown.")
        labels = grouped["category"].astype(str).tolist()
        chart_values = [
            float(value) if isinstance(value, (float, np.floating)) else int(value)
            for value in grouped["value"]
        ]
        if kind in {ChartType.PIE, ChartType.DONUT}:
            trace = {
                "type": "pie",
                "labels": labels,
                "values": chart_values,
                "hole": 0.52 if kind == ChartType.DONUT else 0,
                "hovertemplate": "%{label}<br>%{value}<extra></extra>",
            }
            title = f"Share of rows by {x_name}"
            intent_type = AnalyticalIntent.COMPOSITION
        else:
            trace = {
                "type": "bar",
                "x": labels,
                "y": chart_values,
                "hovertemplate": "%{x}<br>%{y}<extra></extra>",
            }
            title = (
                f"Count by {x_name}"
                if y_name is None
                else f"{aggregation.title()} {y_name} by {x_name}"
            )
            intent_type = AnalyticalIntent.COMPARISON
            layout = {
                "xaxis": {"title": {"text": label(x_name, 64)}},
                "yaxis": {"title": {"text": "Count" if y_name is None else label(y_name, 64)}},
            }
        sampling = Sampling(population_size=len(categories), sample_size=len(categories))

    if sampling.sampling_applied:
        warnings.append("The chart uses evenly spaced rows to stay within the display limit.")
    data_columns = (x_name,) + ((y_name,) if y_name is not None else ())
    evidence.update(
        {
            "valid_observations": sampling.population_size,
            "displayed_observations": sampling.sample_size,
        }
    )
    return ChartSpec(
        chart_id=_chart_id(intent),
        chart_type=kind,
        title=title,
        description="Generated from the requested columns in the stored original dataset.",
        reason="The chart type and columns were explicitly requested in Ask DataForge-AI.",
        priority=1,
        intent=intent_type,
        selection_reason="Explicit user request",
        selection_score=1,
        x_column=x_name,
        y_column=y_name,
        aggregation=aggregation,
        data_columns=data_columns,
        evidence=evidence,
        warnings=tuple(warnings),
        sampling=sampling,
        plotly_spec=plotly_json(trace, title, layout),
    )
