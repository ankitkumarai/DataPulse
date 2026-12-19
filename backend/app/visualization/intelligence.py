"""Bounded metadata selection; no Plotly objects or source-frame mutation."""

import re
from collections import defaultdict
from dataclasses import replace
from itertools import islice

import pandas as pd
from pydantic import JsonValue

from backend.app.analysis.models import EDAReport, NumericAnalysis
from backend.app.analysis.statistics import numeric_array
from backend.app.visualization.models import AnalyticalIntent as Intent
from backend.app.visualization.models import ChartType as Kind
from backend.app.visualization.models import VisualizationOptions
from backend.app.visualization.rules import Candidate, candidates, numeric_reason, protected_columns

INTENTS = {
    Kind.HISTOGRAM: Intent.DISTRIBUTION,
    Kind.BOX: Intent.OUTLIER_ANALYSIS,
    Kind.BAR: Intent.RANKING,
    Kind.SCATTER: Intent.RELATIONSHIP,
    Kind.LINE: Intent.TREND,
    Kind.MISSINGNESS: Intent.MISSINGNESS,
    Kind.PIE: Intent.COMPOSITION,
    Kind.DONUT: Intent.COMPOSITION,
    Kind.AREA: Intent.CUMULATIVE_CHANGE,
    Kind.CORRELATION_HEATMAP: Intent.CORRELATION,
}


def additive(measure: NumericAnalysis) -> bool:
    tokens = set(
        re.split(r"[^a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", measure.column_name).lower())
    )
    return (
        bool(tokens & {"sales", "revenue", "quantity", "units", "volume", "amount", "cost"})
        and not tokens & {"rate", "ratio", "percent", "percentage", "average", "mean", "price"}
        and measure.statistics.min is not None
        and measure.statistics.min >= 0
    )


def group_operation(measure: NumericAnalysis) -> str:
    if additive(measure):
        return "sum"
    return "median" if abs(measure.statistics.skewness or 0) >= 1 else "mean"


def canonical(candidate: Candidate) -> tuple[str, tuple[str, ...], str | None]:
    kind = candidate.kind
    family = "composition" if kind in {Kind.PIE, Kind.DONUT} else str(kind)
    columns = tuple(sorted(candidate.columns)) if kind == Kind.SCATTER else candidate.columns
    return family, columns, candidate.aggregation


def annotated(candidate: Candidate, eda: EDAReport) -> Candidate:
    intent = candidate.intent or (INTENTS[candidate.kind] if candidate.kind else None)
    evidence = candidate.evidence
    observations = evidence.get("finite_count", evidence.get("pair_count", eda.row_count))
    sufficiency = (
        min(10.0, float(observations) / 10) if isinstance(observations, (int, float)) else 0
    )
    strength = 0.0
    if candidate.kind in {Kind.PIE, Kind.DONUT}:
        cat = next(c for c in eda.categorical_analysis if c.column_name == candidate.columns[0])
        sufficiency = min(10.0, cat.non_null_count / 10)
        strength = 12 - cat.unique_count - cat.top_category_percentage / 100
        strength -= 10 * cat.missing_count / max(1, eda.row_count)
    elif candidate.kind in {Kind.HISTOGRAM, Kind.BAR} and (
        candidate.kind == Kind.HISTOGRAM or candidate.aggregation
    ):
        name = candidate.columns[-1]
        stats = next(n.statistics for n in eda.numeric_analysis if n.column_name == name)
        strength = min(10.0, abs(stats.skewness or 0) * 3)
        strength += 3 if stats.outliers and stats.outliers.count else 0
        strength += 4 if candidate.aggregation == "sum" else 0
    if candidate.kind == Kind.SCATTER:
        value = evidence.get("correlation")
        strength = 20 * abs(value) if isinstance(value, (int, float)) else 0
    elif candidate.kind == Kind.BOX:
        stats = next(
            n.statistics for n in eda.numeric_analysis if n.column_name == candidate.columns[0]
        )
        strength = min(15.0, abs(stats.skewness or 0) * 3)
        strength += 5 if stats.outliers and stats.outliers.count else 0
    elif candidate.kind in {Kind.LINE, Kind.AREA, Kind.CORRELATION_HEATMAP}:
        strength = 12
        if candidate.kind == Kind.LINE and candidate.aggregation is None:
            strength += 2
    elif candidate.kind == Kind.MISSINGNESS:
        strength = 15
    return replace(
        candidate,
        intent=intent,
        score=round(50 + sufficiency + strength, 6),
        evidence={
            **evidence,
            "score_components": {
                "semantic_eligibility": 50,
                "data_sufficiency": sufficiency,
                "analytical_evidence": strength,
            },
        },
    )


def temporal_years(
    frame: pd.DataFrame, eda: EDAReport, options: VisualizationOptions, excluded: set[str]
) -> tuple[str, ...]:
    """Repeated integral calendar years; bounds are fixed, never current-clock dependent."""
    names: list[str] = []
    # Only EDA native numeric semantics; numeric text retains its profiling contract.
    for item in eda.numeric_analysis:
        if item.column_name in excluded or numeric_reason(item, eda.row_count, options):
            continue
        stats = item.statistics
        if stats.min is None or stats.max is None or not 1800 <= stats.min < stats.max <= 2200:
            continue
        values = numeric_array(frame[item.column_name]).dropna()
        unique = values.nunique()
        if (
            2 <= unique <= 100
            and unique / len(values) < options.near_unique_ratio
            and values.mod(1).eq(0).all()
        ):
            names.append(item.column_name)
        if len(names) >= options.max_datetime_charts:
            break
    return tuple(names)


def collect(frame: pd.DataFrame, eda: EDAReport, options: VisualizationOptions) -> list[Candidate]:
    """Each intent owns a bounded reservoir so early numeric columns cannot starve it."""
    limit = options.intelligence.max_candidates
    buckets: dict[Intent, list[Candidate]] = defaultdict(list)
    omitted: list[Candidate] = []
    excluded = protected_columns(eda)
    years = temporal_years(frame, eda, options, excluded)
    binary = {
        n.column_name
        for n in eda.numeric_analysis
        if n.statistics.min == 0
        and n.statistics.max == 1
        and frame[n.column_name].dropna().isin((0, 1)).all()
    }
    seen: set[tuple[str, tuple[str, ...], str | None]] = set()

    def add(item: Candidate) -> None:
        if item.omission or item.kind is None:
            if len(omitted) < options.max_omitted_charts:
                omitted.append(item)
            return
        item = annotated(item, eda)
        assert item.intent is not None
        key = canonical(item)
        bucket = buckets[item.intent]
        if key in seen:
            return
        bucket.append(item)
        bucket.sort(key=lambda c: (-c.score, c.columns, str(c.kind), c.aggregation or ""))
        if sum(len(values) for values in buckets.values()) > limit:
            # Evict from the most represented intent; deterministic score breaks ties.
            victim = max(
                (intent for intent in buckets if buckets[intent]),
                key=lambda intent: (len(buckets[intent]), -buckets[intent][-1].score, intent.value),
            )
            removed = buckets[victim].pop()
            seen.discard(canonical(removed))
        if item in bucket:
            seen.add(key)

    scatter_count = 0
    for item in candidates(eda, options):
        if item.omission in {"sensitive_column_excluded", "identifier_excluded"}:
            excluded.update(item.columns)
        if item.kind in {Kind.HISTOGRAM, Kind.BOX, Kind.SCATTER} and set(item.columns) & set(years):
            continue
        if item.kind in {Kind.HISTOGRAM, Kind.BOX, Kind.SCATTER} and set(item.columns) & binary:
            add(replace(item, omission="binary_numeric_encoding"))
            continue
        if item.kind == Kind.SCATTER:
            scatter_count += 1
            if scatter_count > options.intelligence.max_scatter_pairs:
                continue
            if not item.omission and frame[item.columns[0]].equals(frame[item.columns[1]]):
                continue
        add(item)
    numeric = [
        n
        for n in eda.numeric_analysis
        if n.column_name not in excluded
        and n.column_name not in years
        and n.column_name not in binary
        and not numeric_reason(n, eda.row_count, options)
    ]
    eligible_names = {n.column_name for n in numeric}
    columns = tuple(n for n in eda.correlations.columns if n in eligible_names)[
        : options.intelligence.max_heatmap_columns
    ]
    if options.intelligence.enable_heatmap and len(columns) >= 3:
        add(
            Candidate(
                Kind.CORRELATION_HEATMAP,
                columns,
                40,
                "Multiple varying numeric variables support a compact Pearson overview.",
                {
                    "correlation_method": eda.correlations.method,
                    "minimum_pairs": eda.correlations.minimum_pairs,
                },
            )
        )
    for cat in islice(
        (c for c in eda.categorical_analysis if c.column_name not in excluded), limit
    ):
        if not (
            2 <= cat.unique_count <= options.max_categories
            and cat.non_null_count >= options.minimum_observations
            and cat.unique_count / cat.non_null_count < options.near_unique_ratio
        ):
            continue
        if (
            cat.unique_count <= options.intelligence.composition_max_categories
            and cat.unique_count <= len(cat.top_values)
            and cat.top_category_percentage < options.intelligence.composition_max_dominance
            and not any(c.value_truncated for c in cat.top_values)
        ):
            add(
                Candidate(
                    Kind(options.intelligence.composition_style),
                    (cat.column_name,),
                    30,
                    "Complete low-cardinality repeated categories support a composition view.",
                    {
                        "unique_count": cat.unique_count,
                        "top_category_percentage": cat.top_category_percentage,
                    },
                )
            )
        for measure in numeric[: options.max_numeric_measures_per_datetime]:
            operation = group_operation(measure)
            add(
                Candidate(
                    Kind.BAR,
                    (cat.column_name, measure.column_name),
                    30,
                    f"Repeated categories support ranked group {operation} values "
                    "for a varying numeric measure.",
                    {
                        "unique_count": cat.unique_count,
                        "finite_count": measure.statistics.finite_count,
                        "aggregation_basis": "nonnegative magnitude and additive name context"
                        if operation == "sum"
                        else "skewness and numeric semantics",
                    },
                    intent=Intent.COMPARISON,
                    aggregation=operation,
                )
            )
    dates = tuple(
        d.column_name
        for d in eda.datetime_analysis
        if d.column_name not in excluded
        and d.statistics.date_range_seconds
        and d.statistics.date_range_seconds > 0
    )
    for name in (years + dates)[: options.max_datetime_charts]:
        is_year = name in years
        # Repeated periods provide a genuine count trend instead of a flat row index.
        series = frame[name].dropna()
        if len(series) < options.minimum_observations:
            continue
        evidence: dict[str, JsonValue] = {
            "temporal_representation": "calendar_year" if is_year else "native_datetime",
            "non_null_count": len(series),
        }
        if series.nunique() < len(series):
            add(
                Candidate(
                    Kind.LINE,
                    (name,),
                    50,
                    "Repeated temporal periods support chronologically ordered observation counts.",
                    evidence,
                    aggregation="period_count",
                )
            )
        measures = [n for n in numeric if n.column_name != name and additive(n)]
        if options.intelligence.enable_area and measures:
            measure = max(measures, key=lambda n: (n.statistics.std or 0, n.column_name))
            add(
                Candidate(
                    Kind.AREA,
                    (name, measure.column_name),
                    50,
                    "A nonnegative additive magnitude supports cumulative sums "
                    "over observed periods.",
                    evidence,
                    aggregation="cumulative_sum",
                )
            )
        elif options.intelligence.enable_area and series.nunique() < len(series):
            add(
                Candidate(
                    Kind.AREA,
                    (name,),
                    50,
                    "Cumulative observed record counts show accumulated volume; "
                    "they do not measure a population or forecast.",
                    evidence,
                    aggregation="cumulative_count",
                )
            )
    ordered: list[Candidate] = []
    used: dict[Intent, set[str]] = defaultdict(set)

    def pick(intent: Intent) -> Candidate:
        def rank(item: Candidate) -> tuple[float, tuple[str, ...], str]:
            penalty = 0.0
            if intent == Intent.RELATIONSHIP:
                penalty = 10 * len(set(item.columns) & used[intent])
            elif intent == Intent.COMPARISON and item.columns[0] in used[intent]:
                penalty = 2
            return (-item.score + penalty, item.columns, str(item.kind))

        buckets[intent].sort(key=rank)
        chosen = buckets[intent].pop(0)
        used[intent].update(chosen.columns)
        return chosen

    for intent in dict.fromkeys(options.intelligence.diversity_targets):
        if buckets[intent]:
            ordered.append(pick(intent))
    remaining: list[Candidate] = []
    # Repeat coverage rounds; each intent's strongest remaining evidence comes first.
    intent_order = list(dict.fromkeys((*options.intelligence.diversity_targets, *Intent)))
    while any(buckets.values()):
        for intent in intent_order:
            if buckets[intent]:
                remaining.append(pick(intent))
    return omitted + (ordered + remaining)[:limit]
