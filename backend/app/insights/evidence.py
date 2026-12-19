"""Extract aggregate facts from existing reports; never read rows or category labels."""

from dataclasses import dataclass

from backend.app.analysis.models import EDAReport, Shape
from backend.app.insights.models import InsightSeverity as Severity
from backend.app.insights.models import InsightType as Kind
from backend.app.insights.models import Scalar
from backend.app.profiling.models import DatasetProfile
from backend.app.quality.models import DatasetQualityReport


@dataclass(frozen=True)
class Fact:
    kind: Kind
    columns: tuple[str, ...]
    source: str
    evidence: dict[str, Scalar]
    severity: Severity = Severity.INFO


def extract(eda: EDAReport, profile: DatasetProfile, quality: DatasetQualityReport) -> list[Fact]:
    """Inputs must describe the same snapshot; services guarantee snapshot provenance."""
    EDAReport.model_validate(eda.model_dump())
    DatasetProfile.model_validate(profile.model_dump())
    DatasetQualityReport.model_validate(quality.model_dump())
    names = {c.column_name for c in profile.columns}
    if (
        (eda.dataset_id is not None and eda.dataset_id != profile.dataset_id)
        or quality.dataset_id != profile.dataset_id
        or quality.profile_rule_version != profile.rule_version
        or (eda.row_count, eda.column_count) != (profile.row_count, profile.column_count)
        or names != {name for group in eda.feature_types.values() for name in group}
    ):
        raise ValueError("Insight evidence snapshots do not match")
    facts = []
    for missing in eda.missingness:
        if missing.missing_count and missing.missing_percentage >= 20:
            facts.append(
                Fact(
                    Kind.MISSINGNESS,
                    (missing.column_name,),
                    "eda.missingness",
                    {
                        "metric": "missing_percentage",
                        "value": missing.missing_percentage,
                        "missing_count": missing.missing_count,
                        "threshold": 20.0,
                    },
                    Severity.IMPORTANT if missing.missing_percentage >= 50 else Severity.WARNING,
                )
            )
    for numeric in eda.numeric_analysis:
        stats = numeric.statistics
        if numeric.distribution_shape != Shape.UNAVAILABLE:
            facts.append(
                Fact(
                    Kind.DISTRIBUTION,
                    (numeric.column_name,),
                    "eda.numeric_analysis",
                    {
                        "metric": "distribution_shape",
                        "value": numeric.distribution_shape.value,
                        "skewness": stats.skewness,
                        "finite_count": stats.finite_count,
                        "threshold": eda.options.symmetric_skewness_threshold,
                    },
                )
            )
        outliers = stats.outliers
        if outliers is not None and outliers.status == "assessed" and outliers.count:
            facts.append(
                Fact(
                    Kind.OUTLIER,
                    (numeric.column_name,),
                    "eda.numeric_analysis.outliers",
                    {
                        "metric": "iqr_outlier_count",
                        "value": outliers.count,
                        "percentage": outliers.percentage,
                        "finite_count": outliers.finite_count,
                        "lower_fence": outliers.lower_fence,
                        "upper_fence": outliers.upper_fence,
                        "multiplier": outliers.multiplier,
                        "method": outliers.method,
                    },
                    Severity.WARNING,
                )
            )
    for pair in eda.correlations.strong_pairs:
        if abs(pair.correlation) >= eda.options.strong_correlation_threshold:
            facts.append(
                Fact(
                    Kind.CORRELATION,
                    (pair.column_a, pair.column_b),
                    "eda.correlations.strong_pairs",
                    {
                        "metric": "pearson_correlation",
                        "value": pair.correlation,
                        "absolute_correlation": abs(pair.correlation),
                        "method": pair.method,
                        "pair_count": pair.pair_count,
                        "threshold": eda.options.strong_correlation_threshold,
                    },
                )
            )
    for category in eda.categorical_analysis:
        if category.non_null_count and (
            category.top_category_percentage >= eda.options.dominant_category_percentage
        ):
            facts.append(
                Fact(
                    Kind.CATEGORICAL,
                    (category.column_name,),
                    "eda.categorical_analysis",
                    {
                        "metric": "top_category_percentage",
                        "value": category.top_category_percentage,
                        "unique_count": category.unique_count,
                        "non_null_count": category.non_null_count,
                        "threshold": eda.options.dominant_category_percentage,
                    },
                )
            )
    for date in eda.datetime_analysis:
        dates = date.statistics
        if dates.count and dates.date_range_seconds is not None and dates.warning is None:
            facts.append(
                Fact(
                    Kind.TEMPORAL,
                    (date.column_name,),
                    "eda.datetime_analysis",
                    {
                        "metric": "date_range_seconds",
                        "value": dates.date_range_seconds,
                        "minimum_datetime": dates.minimum_datetime,
                        "maximum_datetime": dates.maximum_datetime,
                        "count": dates.count,
                    },
                )
            )
    for column in profile.columns:
        if column.is_high_cardinality or column.is_potential_identifier:
            facts.append(
                Fact(
                    Kind.CARDINALITY,
                    (column.column_name,),
                    "profile.columns",
                    {
                        "metric": "unique_percentage",
                        "value": column.unique_percentage,
                        "unique_count": column.unique_count,
                        "non_null_count": column.non_null_count,
                        "semantic_type": column.semantic_type,
                        "potential_identifier": column.is_potential_identifier,
                        "high_cardinality": column.is_high_cardinality,
                    },
                )
            )
    for dimension in quality.dimensions:
        if dimension.score is not None:
            facts.append(
                Fact(
                    Kind.QUALITY,
                    (),
                    "quality.dimensions",
                    {
                        "metric": "dimension_score",
                        "dimension": dimension.dimension.value,
                        "value": dimension.score,
                        "status": dimension.status.value,
                        "issue_count": dimension.issue_count,
                    },
                    Severity.WARNING
                    if dimension.status.value in {"needs_attention", "poor", "critical"}
                    else Severity.INFO,
                )
            )
    return facts
