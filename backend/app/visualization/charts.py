"""Bounded Plotly data built from summaries or disclosed deterministic selections."""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pydantic import JsonValue

from backend.app.analysis.models import EDAReport
from backend.app.analysis.statistics import numeric_array
from backend.app.visualization.errors import ChartUnavailable
from backend.app.visualization.models import ChartType, Sampling, VisualizationOptions
from backend.app.visualization.rules import Candidate
from backend.app.visualization.serialization import label, plotly_json


@dataclass(frozen=True)
class Rendered:
    title: str
    spec: dict[str, JsonValue]
    aggregation: str | None
    sampling: Sampling
    evidence: dict[str, JsonValue]
    warnings: tuple[str, ...]


def positions(size: int, limit: int) -> list[int]:
    return np.linspace(0, size - 1, min(size, limit), dtype=np.int64).tolist() if size else []


def render(
    candidate: Candidate, frame: pd.DataFrame, eda: EDAReport, options: VisualizationOptions
) -> Rendered:
    if (
        candidate.kind
        in {ChartType.PIE, ChartType.DONUT, ChartType.AREA, ChartType.CORRELATION_HEATMAP}
        or candidate.aggregation
    ):
        from backend.app.visualization.extended_charts import render_extended

        return render_extended(candidate, frame, eda, options)
    kind = candidate.kind
    names = candidate.columns
    title = f"{kind.value if kind else 'Chart'}: " + " / ".join(
        label(n, options.max_label_length) for n in names[:2]
    )
    display = [label(n, options.max_label_length) for n in names[:2]]
    if kind == ChartType.HISTOGRAM:
        title = f"{display[0]} distribution"
    elif kind == ChartType.BOX:
        title = f"{display[0]} spread and quartiles"
    elif kind == ChartType.BAR:
        title = f"Record counts by {display[0]}"
    elif kind == ChartType.SCATTER:
        title = f"{display[0]} vs {display[1]}"
    elif kind == ChartType.LINE:
        title = f"{display[1]} over {display[0]}"
    elif kind == ChartType.MISSINGNESS:
        title = "Missing observations by column"
    trace: dict[str, object] = {}
    layout: dict[str, object] = {}
    evidence: dict[str, JsonValue] = {}
    warnings: list[str] = []
    aggregation = None
    population = sample_size = 0
    if any(len(name) > options.max_label_length for name in names):
        warnings.append(
            "Column labels were truncated for display; metadata retains column identity."
        )
    if kind == ChartType.HISTOGRAM:
        values = numeric_array(frame[names[0]]).dropna()
        population = sample_size = len(values)
        bins = max(
            options.min_histogram_bins,
            min(options.max_histogram_bins, math.ceil(math.sqrt(population))),
        )
        scale = float(values.abs().max()) or 1.0
        counts, scaled_edges = np.histogram(values.to_numpy() / scale, bins=bins)
        edges = scaled_edges * scale
        centers = ((scaled_edges[:-1] + scaled_edges[1:]) / 2) * scale
        widths = np.diff(scaled_edges) * scale
        if (
            not np.isfinite(edges).all()
            or not np.isfinite(widths).all()
            or not (np.diff(edges) > 0).all()
        ):
            raise ChartUnavailable("unrepresentable_histogram_bins")
        trace = {
            "type": "bar",
            "x": centers.tolist(),
            "y": counts.tolist(),
            "width": widths.tolist(),
            "hovertemplate": "Center: %{x}<br>Count: %{y}<extra></extra>",
        }
        layout = {
            "bargap": 0,
            "xaxis": {"title": {"text": label(names[0], options.max_label_length)}},
            "yaxis": {"title": {"text": "Finite observation count"}},
        }
        aggregation = "equal_width_histogram_counts"
        evidence.update(bin_count=bins, bin_edges=edges.tolist(), finite_count=population)
        warnings.append(
            "Histogram counts use all finite observations; last bin includes the upper edge."
        )
    elif kind == ChartType.BOX:
        stats = next(n.statistics for n in eda.numeric_analysis if n.column_name == names[0])
        if any(value is None for value in (stats.q1, stats.median, stats.q3, stats.min, stats.max)):
            raise ChartUnavailable("unavailable_box_summary")
        trace = {
            "type": "box",
            "q1": [stats.q1],
            "median": [stats.median],
            "q3": [stats.q3],
            "lowerfence": [stats.min],
            "upperfence": [stats.max],
            "boxpoints": False,
            "name": label(names[0], options.max_label_length),
        }
        population = sample_size = stats.finite_count
        aggregation = "eda_quartiles_min_max_whiskers"
        evidence.update(finite_count=population, q1=stats.q1, median=stats.median, q3=stats.q3)
        warnings.append(
            "Whiskers show the full finite min/max, not Tukey fences. "
            "Individual points are not rendered."
        )
    elif kind in {ChartType.BAR, ChartType.MISSINGNESS}:
        if kind == ChartType.BAR:
            cat = next(c for c in eda.categorical_analysis if c.column_name == names[0])
            categories = cat.top_values[: min(options.top_n_categories, options.max_categories)]
            if not categories:
                raise ChartUnavailable("unavailable_category_frequencies")
            labels = [label(c.value, options.max_label_length) for c in categories]
            counts_list = [c.count for c in categories]
            population = cat.non_null_count
            sample_size = population
            aggregation = "eda_top_category_counts"
            evidence.update(
                displayed_categories=len(categories),
                total_categories=cat.unique_count,
                displayed_observations=sum(counts_list),
                omitted_observations=population - sum(counts_list),
            )
            if any(
                c.value_truncated or len(c.value) > options.max_label_length for c in categories
            ):
                warnings.append(
                    "Category labels were truncated; distinct ordinal keys prevent merged bars."
                )
            if len(categories) < cat.unique_count:
                warnings.append(
                    "Only available top categories are shown; no Other category was invented."
                )
        else:
            metrics = {m.column_name: m for m in eda.missingness}
            labels = [label(name, options.max_label_length) for name in names]
            counts_list = [metrics[name].missing_count for name in names]
            population = sample_size = eda.row_count
            aggregation = "eda_missing_counts"
            evidence["missing_percentages"] = [metrics[name].missing_percentage for name in names]
            if candidate.evidence["eligible_columns"] != len(names):
                warnings.append("Missingness display is limited to the highest-ranked columns.")
        if len(set(labels)) < len(labels):
            warnings.append("Display labels collide; ordinal category keys preserve separate bars.")
        keys = [f"category-{i}" for i in range(len(labels))]
        trace = {
            "type": "bar",
            "x": keys,
            "y": counts_list,
            "text": labels,
            "hovertemplate": "%{text}<br>Count: %{y}<extra></extra>",
        }
        layout = {
            "xaxis": {
                "tickmode": "array",
                "tickvals": keys,
                "ticktext": labels,
                "categoryorder": "array",
                "categoryarray": keys,
            },
            "yaxis": {"title": {"text": "Count"}},
        }
    elif kind in {ChartType.SCATTER, ChartType.LINE}:
        numeric = numeric_array(frame[names[1]])
        if kind == ChartType.SCATTER:
            x = numeric_array(frame[names[0]])
            mask = x.notna() & numeric.notna()
            temporary = pd.DataFrame({"x": x[mask], "y": numeric[mask]})
            limit = options.max_scatter_points
        else:
            # Timestamp conversion is only for plotting native datetimes, never inference.
            x = frame[names[0]].reset_index(drop=True)
            mask = x.notna() & numeric.notna()
            temporary = pd.DataFrame({"x": x[mask], "y": numeric[mask]}).sort_values(
                "x", kind="stable"
            )
            limit = options.max_line_points
            if temporary["x"].nunique() < 2:
                raise ChartUnavailable("insufficient_paired_temporal_variation")
            evidence["duplicate_timestamp_count"] = int(temporary["x"].duplicated().sum())
            warnings.append(
                "Observation-level line; duplicate timestamps retain source "
                "order. No trend or seasonality inference."
            )
        population = len(temporary)
        if population < options.minimum_observations:
            raise ChartUnavailable("insufficient_paired_observations")
        displayed = temporary.iloc[positions(population, limit)]
        sample_size = len(displayed)
        x_values = (
            [pd.Timestamp(value).isoformat() for value in displayed["x"]]
            if kind == ChartType.LINE
            else displayed["x"].tolist()
        )
        trace = {
            "type": "scatter",
            "mode": "lines+markers" if kind == ChartType.LINE else "markers",
            "x": x_values,
            "y": displayed["y"].tolist(),
            "hovertemplate": "%{x}<br>%{y}<extra></extra>",
            "connectgaps": False,
        }
        layout = {
            "xaxis": {"title": {"text": label(names[0], options.max_label_length)}},
            "yaxis": {"title": {"text": label(names[1], options.max_label_length)}},
        }
    else:
        raise ChartUnavailable("unsupported_chart_type")
    if kind in {ChartType.HISTOGRAM, ChartType.BOX, ChartType.SCATTER, ChartType.LINE}:
        evidence["excluded_rows"] = len(frame) - population
        if population < len(frame):
            warnings.append(
                "Missing/nonfinite plotting observations were excluded only from this chart."
            )
    sampled = sample_size < population
    if sampled:
        warnings.append(
            "Evenly spaced positional selection is bounded and deterministic, "
            "not a statistical sample."
        )
    return Rendered(
        title=title,
        spec=plotly_json(trace, title, layout),
        aggregation=aggregation,
        sampling=Sampling(
            population_size=population,
            sample_size=sample_size,
            sampling_applied=sampled,
            sampling_method="evenly_spaced_positions" if sampled else "none",
        ),
        evidence=evidence,
        warnings=tuple(warnings),
    )
