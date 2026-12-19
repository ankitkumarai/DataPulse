"""Chart eligibility from EDA only; no independent type inference or correlations."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from pydantic import JsonValue

from backend.app.analysis.models import EDAReport, NumericAnalysis
from backend.app.profiling.models import SemanticType
from backend.app.visualization.models import AnalyticalIntent, ChartType, VisualizationOptions


@dataclass(frozen=True)
class Candidate:
    kind: ChartType | None
    columns: tuple[str, ...]
    priority: int
    reason: str
    evidence: dict[str, JsonValue]
    omission: str | None = None
    intent: AnalyticalIntent | None = None
    aggregation: str | None = None
    score: float = 0


def protected_columns(eda: EDAReport) -> set[str]:
    return set(eda.feature_types.get("identifier", ())) | {
        item.column_name
        for item in eda.correlations.excluded_columns
        if item.reason == "identifier_protection"
    }


def numeric_reason(
    numeric: NumericAnalysis, rows: int, options: VisualizationOptions
) -> str | None:
    stats = numeric.statistics
    if numeric.unavailable_reason or stats.unrepresentable_count:
        return "nonfinite_data"
    if stats.finite_count < options.minimum_observations:
        return "insufficient_observations"
    if stats.min is None or stats.max is None or stats.min == stats.max:
        return "constant_column"
    if rows and numeric.missing_count * 100 / rows >= options.maximum_missing_percentage:
        return "overwhelming_missingness"
    return None


def candidates(eda: EDAReport, options: VisualizationOptions) -> Iterator[Candidate]:
    sensitive_tokens = {
        "password",
        "passwd",
        "secret",
        "secrets",
        "credential",
        "credentials",
        "token",
        "tokens",
        "authorization",
        "cookie",
        "session",
    }
    sensitive = {
        name
        for names in eda.feature_types.values()
        for name in names
        if sensitive_tokens.intersection(
            re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower())
        )
    }
    protected = protected_columns(eda) | sensitive
    for name in sorted(protected):
        yield Candidate(
            None,
            (name,),
            0,
            "",
            {},
            "sensitive_column_excluded" if name in sensitive else "identifier_excluded",
        )
    missing = sorted(
        (m for m in eda.missingness if m.missing_count and m.column_name not in protected),
        key=lambda m: (-m.missing_percentage, -m.missing_count, m.column_name),
    )
    if missing:
        yield Candidate(
            ChartType.MISSINGNESS,
            tuple(m.column_name for m in missing[: options.max_missingness_columns]),
            10,
            "Observed missingness warrants a bounded column overview.",
            {
                "eligible_columns": len(missing),
                "displayed_columns": min(len(missing), options.max_missingness_columns),
            },
        )
    eligible: list[NumericAnalysis] = []
    for numeric in sorted(
        eda.numeric_analysis,
        key=lambda n: (n.missing_count, -n.statistics.finite_count, n.column_name),
    ):
        if numeric.column_name in protected:
            continue
        reason = numeric_reason(numeric, eda.row_count, options)
        evidence: dict[str, JsonValue] = {
            "semantic_type": "numeric",
            "finite_count": numeric.statistics.finite_count,
            "missing_count": numeric.missing_count,
            "is_identifier": False,
            "positive_infinity_count": numeric.statistics.positive_infinity_count,
            "negative_infinity_count": numeric.statistics.negative_infinity_count,
        }
        for kind in (ChartType.HISTOGRAM, ChartType.BOX):
            yield Candidate(
                kind,
                (numeric.column_name,),
                20,
                (
                    "Numeric variation with sufficient finite observations supports a "
                    "distribution view."
                ),
                evidence,
                reason,
            )
        if reason is None:
            eligible.append(numeric)
    for cat in sorted(eda.categorical_analysis, key=lambda c: (c.missing_count, c.column_name)):
        if cat.column_name in protected:
            continue
        reason = None
        if cat.non_null_count < options.minimum_observations:
            reason = "insufficient_observations"
        elif cat.unique_count <= 1:
            reason = "constant_column" if cat.unique_count else "insufficient_observations"
        elif cat.unique_count > options.max_categories or (
            cat.non_null_count >= options.minimum_observations
            and cat.unique_count / cat.non_null_count >= options.near_unique_ratio
        ):
            reason = "too_high_cardinality"
        yield Candidate(
            ChartType.BAR,
            (cat.column_name,),
            30,
            "Bounded category frequencies describe a repeated categorical variable.",
            {
                "unique_count": cat.unique_count,
                "top_category_percentage": cat.top_category_percentage,
            },
            reason,
        )
    eligible_names = {n.column_name for n in eligible}
    correlation_excluded = {ex.column_name for ex in eda.correlations.excluded_columns}
    seen: set[tuple[str, ...]] = set()
    for pair in sorted(
        eda.correlations.strong_pairs, key=lambda p: (-abs(p.correlation), p.column_a, p.column_b)
    ):
        names = tuple(sorted((pair.column_a, pair.column_b)))
        if names in seen or names[0] == names[1]:
            continue
        seen.add(names)
        reason = None
        if not set(names) <= eligible_names or set(names) & correlation_excluded:
            reason = "unsuitable_numeric_pair"
        elif abs(pair.correlation) < options.strong_correlation_threshold:
            reason = "below_correlation_threshold"
        elif pair.pair_count < options.minimum_observations:
            reason = "insufficient_observations"
        yield Candidate(
            ChartType.SCATTER,
            names,
            40,
            "EDA identifies a strong Pearson association; this is not evidence of causality.",
            {
                "correlation": pair.correlation,
                "correlation_method": "pearson",
                "pair_count": pair.pair_count,
                "threshold": options.strong_correlation_threshold,
            },
            reason,
        )
    for index, date in enumerate(sorted(eda.datetime_analysis, key=lambda d: d.column_name)):
        if date.column_name in protected:
            continue
        stats = date.statistics
        reason = None
        if index >= options.max_datetime_charts:
            reason = "datetime_candidate_limit"
        elif stats.warning or stats.date_range_seconds is None or stats.date_range_seconds <= 0:
            reason = "insufficient_temporal_variation"
        elif not eligible:
            reason = "no_suitable_measure"
        if reason:
            yield Candidate(ChartType.LINE, (date.column_name,), 50, "", {}, reason)
            continue
        for numeric in eligible[: options.max_numeric_measures_per_datetime]:
            yield Candidate(
                ChartType.LINE,
                (date.column_name, numeric.column_name),
                50,
                (
                    "Native datetimes and a varying numeric measure support an "
                    "observation-level time view."
                ),
                {
                    "date_range_seconds": stats.date_range_seconds,
                    "finite_count": numeric.statistics.finite_count,
                },
            )
    unsupported: tuple[SemanticType, ...] = ("text", "unknown", "datetime_candidate")
    for semantic in unsupported:
        for name in sorted(eda.feature_types.get(semantic, ())):
            if name not in protected:
                yield Candidate(None, (name,), 60, "", {}, "unsupported_semantic_type")
