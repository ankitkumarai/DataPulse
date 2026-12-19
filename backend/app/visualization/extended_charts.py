"""Explicit, bounded rendering of selected aggregate/composition/matrix candidates."""

import math

import pandas as pd
from pydantic import JsonValue

from backend.app.analysis.models import EDAReport
from backend.app.analysis.statistics import numeric_array
from backend.app.visualization.charts import Rendered, positions
from backend.app.visualization.errors import ChartUnavailable
from backend.app.visualization.models import ChartType as Kind
from backend.app.visualization.models import Sampling, VisualizationOptions
from backend.app.visualization.rules import Candidate
from backend.app.visualization.serialization import label, plotly_json


def render_extended(
    candidate: Candidate, frame: pd.DataFrame, eda: EDAReport, options: VisualizationOptions
) -> Rendered:
    names, kind = candidate.columns, candidate.kind
    labels = [label(n, options.max_label_length) for n in names]
    trace: dict[str, object]
    layout: dict[str, object] = {}
    evidence: dict[str, JsonValue] = {}
    warnings: list[str] = []
    aggregation = candidate.aggregation
    population = sample = eda.row_count
    if kind in {Kind.PIE, Kind.DONUT}:
        cat = next(c for c in eda.categorical_analysis if c.column_name == names[0])
        values = list(cat.top_values)
        if len(values) != cat.unique_count or any(v.value_truncated for v in values):
            raise ChartUnavailable("incomplete_composition")
        display = [label(v.value, options.max_label_length) for v in values]
        if len(set(display)) != len(display):
            raise ChartUnavailable("colliding_composition_labels")
        trace = {
            "type": "pie",
            "labels": display,
            "values": [v.count for v in values],
            "hole": 0.45 if kind == Kind.DONUT else 0,
            "sort": False,
            "textinfo": "label+percent",
            "hovertemplate": "%{label}<br>%{value}<extra></extra>",
        }
        title = f"Composition of {labels[0]}"
        aggregation = "eda_category_counts"
        population = sample = cat.non_null_count
        evidence["non_null_count"] = population
    elif kind == Kind.CORRELATION_HEATMAP:
        indexes = [eda.correlations.columns.index(n) for n in names]
        matrix = [[eda.correlations.matrix[i][j] for j in indexes] for i in indexes]
        keys = [f"feature-{i}" for i in range(len(names))]
        trace = {
            "type": "heatmap",
            "x": keys,
            "y": keys,
            "z": matrix,
            "zmin": -1,
            "zmax": 1,
            "colorscale": [[0, "#2166ac"], [0.5, "#f7f7f7"], [1, "#b2182b"]],
            "hoverongaps": False,
            "hovertemplate": "%{z:.3f}<extra></extra>",
        }
        axis = {"tickmode": "array", "tickvals": keys, "ticktext": labels}
        layout = {"xaxis": axis, "yaxis": axis}
        title = "Numeric feature correlation"
        aggregation = "eda_pearson_matrix"
        evidence["pair_counts"] = [
            [eda.correlations.pair_counts[i][j] for j in indexes] for i in indexes
        ]
        warnings.append(
            "Pairwise finite counts can differ by cell; blank cells are unavailable, not zero."
        )
    elif kind == Kind.BAR:
        category = frame[names[0]].reset_index(drop=True)
        measure = numeric_array(frame[names[1]])
        temporary = pd.DataFrame({"category": category, "measure": measure}).dropna()
        grouped = temporary.groupby("category", observed=True, sort=False)["measure"]
        # Scaled means avoid overflowing a finite sum for extreme native numbers.
        scale = float(temporary["measure"].abs().max()) or 1.0
        scaled = temporary.assign(measure=temporary["measure"] / scale).groupby(
            "category", observed=True, sort=False
        )["measure"]
        if aggregation == "median":
            summaries = scaled.median() * scale
        elif aggregation == "sum":
            summaries = scaled.sum(min_count=1) * scale
        else:
            summaries = scaled.mean() * scale
        counts = grouped.count()
        ranked = sorted(
            (
                (str(k), float(v), int(count))
                for (k, v), count in zip(summaries.items(), counts, strict=True)
                if math.isfinite(v) and count >= options.minimum_observations
            ),
            key=lambda row: (-row[1], row[0]),
        )[: options.top_n_categories]
        if len(ranked) < 2:
            raise ChartUnavailable("insufficient_group_observations")
        keys = [f"category-{i}" for i in range(len(ranked))]
        display = [label(row[0], options.max_label_length) for row in ranked]
        trace = {
            "type": "bar",
            "x": keys,
            "y": [r[1] for r in ranked],
            "text": display,
            "hovertemplate": "%{text}<br>%{y}<extra></extra>",
        }
        layout = {
            "xaxis": {"tickmode": "array", "tickvals": keys, "ticktext": display},
            "yaxis": {"title": {"text": f"{aggregation} {labels[1]}"}},
        }
        title = f"{str(aggregation).capitalize()} {labels[1]} by {labels[0]}"
        population = sample = len(temporary)
        evidence["group_counts"] = [r[2] for r in ranked]
        warnings.append(
            "Ranked group aggregates exclude missing/nonfinite pairs; small groups and "
            "categories beyond the display limit are omitted."
        )
    elif kind in {Kind.LINE, Kind.AREA}:
        series = frame[names[0]].dropna()
        counts = series.value_counts(sort=False).sort_index()
        if aggregation == "cumulative_sum":
            temporary = pd.DataFrame(
                {
                    "time": frame[names[0]].reset_index(drop=True),
                    "value": numeric_array(frame[names[1]]),
                }
            ).dropna()
            counts = temporary.groupby("time", sort=True)["value"].sum(min_count=1)
            if len(temporary) < options.minimum_observations or len(counts) < 2:
                raise ChartUnavailable("insufficient_paired_temporal_variation")
        is_year = candidate.evidence.get("temporal_representation") == "calendar_year"
        x = [
            f"{int(v):04d}-01-01T00:00:00" if is_year else pd.Timestamp(v).isoformat()
            for v in counts.index
        ]
        y = counts.cumsum() if kind == Kind.AREA else counts
        if not all(math.isfinite(float(v)) for v in y):
            raise ChartUnavailable("nonfinite_aggregate")
        selected = positions(len(counts), options.max_line_points)
        trace = {
            "type": "scatter",
            "mode": "lines+markers",
            "x": [x[i] for i in selected],
            "y": [float(y.iloc[i]) for i in selected],
            "connectgaps": False,
            "hovertemplate": "%{x}<br>Records: %{y}<extra></extra>",
        }
        if kind == Kind.AREA:
            trace["fill"] = "tozeroy"
        measure_label = labels[1] if aggregation == "cumulative_sum" else "records"
        title = (
            f"{'Cumulative ' + measure_label if kind == Kind.AREA else 'Record count'} "
            f"by {labels[0]}"
        )
        layout = {
            "xaxis": {"title": {"text": labels[0]}},
            "yaxis": {"title": {"text": measure_label}},
        }
        population, sample = len(counts), len(selected)
        evidence.update(observation_count=len(series), period_count=len(counts))
        warnings.append(
            "Only observed periods are shown; absent periods are not filled. "
            "Cumulative records do not imply a current population."
        )
    else:
        raise ChartUnavailable("unsupported_chart_type")
    sampled = sample < population
    return Rendered(
        title,
        plotly_json(trace, title, layout),
        aggregation,
        Sampling(
            population_size=population,
            sample_size=sample,
            sampling_applied=sampled,
            sampling_method="evenly_spaced_positions" if sampled else "none",
        ),
        evidence,
        tuple(warnings),
    )
