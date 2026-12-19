"""Centralized conservative rules operating only on existing profile measurements."""

from collections import Counter
from urllib.parse import quote

from backend.app.profiling.models import ColumnProfile, DatasetProfile
from backend.app.quality.models import (
    Dimension,
    DimensionEvidence,
    IssueCategory,
    QualityIssue,
    Severity,
)

MISSING_WARNING_PERCENT = 20.0
MISSING_CRITICAL_PERCENT = 50.0
DUPLICATE_WARNING_PERCENT = 5.0
DUPLICATE_CRITICAL_PERCENT = 20.0
INFINITY_CRITICAL_PERCENT = 5.0
UNKNOWN_WARNING_COLUMN_PERCENT = 20.0
OUTLIER_WARNING_PERCENT = 1.0
OUTLIER_SUBSTANTIAL_PERCENT = 5.0  # Still a warning: statistical extremes may be legitimate.


def _percent(count: int, total: int) -> float:
    return 100.0 * count / total if total else 0.0


def _severity(value: float, warning: float, critical: float) -> Severity:
    if value >= critical:
        return Severity.CRITICAL
    return Severity.WARNING if value >= warning else Severity.INFO


def _issue(
    rule: str,
    dimension: Dimension,
    category: IssueCategory,
    severity: Severity,
    column: str | None,
    message: str,
    metric: str,
    value: int | float,
    recommendation: str,
    *,
    threshold: float | None = None,
    affected_rows: int | None = None,
    affected_percentage: float | None = None,
    affects_score: bool = False,
) -> QualityIssue:
    scope = "dataset" if column is None else "column:" + quote(column, safe="")
    return QualityIssue(
        id=f"{rule}:{scope}",
        dimension=dimension,
        category=category,
        severity=severity,
        title=rule.replace("_", " ").capitalize(),
        message=message,
        column_name=column,
        metric=metric,
        value=value,
        threshold=threshold,
        affected_rows=affected_rows,
        affected_percentage=affected_percentage,
        affects_score=affects_score,
        recommendation=recommendation,
    )


def _completeness(profile: DatasetProfile, issues: list[QualityIssue]) -> DimensionEvidence:
    for column in profile.columns:
        if column.missing_count == 0:
            continue
        severity = _severity(
            column.missing_percentage, MISSING_WARNING_PERCENT, MISSING_CRITICAL_PERCENT
        )
        issues.append(
            _issue(
                "all_null_column" if column.is_all_null else "missing_values",
                Dimension.COMPLETENESS,
                IssueCategory.COMPLETENESS,
                severity,
                column.column_name,
                f'Column "{column.column_name}" has {column.missing_count} missing values '
                f"({column.missing_percentage:.2f}%)."
                + (" No observed values are available." if column.is_all_null else ""),
                "missing_percentage",
                column.missing_percentage,
                "Review source availability and the column's role before choosing treatment.",
                threshold=MISSING_CRITICAL_PERCENT
                if severity == Severity.CRITICAL
                else (MISSING_WARNING_PERCENT if severity == Severity.WARNING else 0),
                affected_rows=column.missing_count,
                affected_percentage=column.missing_percentage,
                affects_score=True,
            )
        )
    return DimensionEvidence(
        affected_count=profile.missing_cell_count,
        evaluated_count=profile.row_count * profile.column_count,
        indicators={
            "missing_cells": profile.missing_cell_count,
            "all_null_columns": sum(column.is_all_null for column in profile.columns),
        },
        explanation=(
            "Completeness measures present cells using pandas null semantics; "
            "CSV empty strings are values."
        ),
    )


def _uniqueness(profile: DatasetProfile, issues: list[QualityIssue]) -> DimensionEvidence:
    # No meaningful row identity exists when the dataset has no columns.
    assessed = profile.row_count > 0 and profile.column_count > 0
    if assessed and profile.duplicate_row_count:
        severity = _severity(
            profile.duplicate_row_percentage, DUPLICATE_WARNING_PERCENT, DUPLICATE_CRITICAL_PERCENT
        )
        issues.append(
            _issue(
                "duplicate_rows",
                Dimension.UNIQUENESS,
                IssueCategory.UNIQUENESS,
                severity,
                None,
                f"{profile.duplicate_row_count} duplicate rows detected "
                f"({profile.duplicate_row_percentage:.2f}%); "
                "counts exclude the first occurrence of each full row.",
                "duplicate_row_percentage",
                profile.duplicate_row_percentage,
                "Investigate record identity and whether repeated observations are intentional.",
                threshold=DUPLICATE_CRITICAL_PERCENT
                if severity == Severity.CRITICAL
                else (DUPLICATE_WARNING_PERCENT if severity == Severity.WARNING else 0),
                affected_rows=profile.duplicate_row_count,
                affected_percentage=profile.duplicate_row_percentage,
                affects_score=True,
            )
        )
    return DimensionEvidence(
        affected_count=profile.duplicate_row_count if assessed else 0,
        evaluated_count=profile.row_count if assessed else 0,
        indicators={
            "duplicate_rows": profile.duplicate_row_count,
            "potential_identifier_columns": len(profile.potential_identifier_columns),
            "high_cardinality_columns": len(profile.high_cardinality_columns),
        },
        explanation=(
            "Uniqueness measures full-row repetitions. "
            "Identifier and high-cardinality columns incur no penalty."
        ),
    )


def _validity(profile: DatasetProfile, issues: list[QualityIssue]) -> DimensionEvidence:
    positive = negative = evaluated = unrepresentable = 0
    for column in profile.columns:
        stats = column.numeric_statistics
        if stats is None:
            continue
        positive += stats.positive_infinity_count
        negative += stats.negative_infinity_count
        unrepresentable += stats.unrepresentable_count
        evaluated += stats.count - stats.unrepresentable_count
        for rule, count, label in (
            ("positive_infinity", stats.positive_infinity_count, "positive-infinity"),
            ("negative_infinity", stats.negative_infinity_count, "negative-infinity"),
        ):
            if not count:
                continue
            proportion = _percent(count, stats.count)
            issues.append(
                _issue(
                    rule,
                    Dimension.VALIDITY,
                    IssueCategory.VALIDITY,
                    Severity.CRITICAL
                    if proportion >= INFINITY_CRITICAL_PERCENT
                    else Severity.WARNING,
                    column.column_name,
                    f'Column "{column.column_name}" contains {count} {label} values '
                    f"({proportion:.2f}% of non-null values).",
                    rule + "_percentage",
                    proportion,
                    "Inspect source calculations and infinite values before analysis.",
                    threshold=INFINITY_CRITICAL_PERCENT,
                    affected_rows=count,
                    affected_percentage=proportion,
                    affects_score=True,
                )
            )
        if stats.unrepresentable_count:
            issues.append(
                _issue(
                    "numeric_precision_limit",
                    Dimension.VALIDITY,
                    IssueCategory.SCHEMA,
                    Severity.WARNING,
                    column.column_name,
                    "Some numbers exceed profiling precision; validity is not established.",
                    "unrepresentable_count",
                    stats.unrepresentable_count,
                    "Review numeric range and precision requirements before analysis.",
                    affected_rows=stats.unrepresentable_count,
                    affected_percentage=_percent(stats.unrepresentable_count, stats.count),
                )
            )
    return DimensionEvidence(
        affected_count=positive + negative,
        evaluated_count=evaluated,
        indicators={
            "positive_infinity_count": positive,
            "negative_infinity_count": negative,
            "unrepresentable_count": unrepresentable,
        },
        explanation=(
            "Validity screens assessed non-null native numeric values for infinity only; "
            "schema uncertainty is advisory, not proof of invalidity."
        ),
    )


def _fragmentation(column: ColumnProfile) -> tuple[int, int, int]:
    stats = column.categorical_statistics
    if stats is None:
        return 0, 0, 0
    groups: dict[str, list[int]] = {}
    # Numeric and string category values can share a rendered label. Such entries
    # provide insufficient representation evidence; exclude rather than guess.
    label_counts = Counter(category.value for category in stats.top_categories)
    for category in stats.top_categories:
        if not category.value_truncated and label_counts[category.value] == 1:
            groups.setdefault(category.value.strip().casefold(), []).append(category.count)
    observed = sum(sum(counts) for counts in groups.values())
    fragmented = [counts for counts in groups.values() if len(counts) > 1]
    # Count non-dominant representations, not every row in a potentially matching group.
    affected = sum(sum(counts) - max(counts) for counts in fragmented)
    return affected, observed, len(fragmented)


def _consistency(profile: DatasetProfile, issues: list[QualityIssue]) -> DimensionEvidence:
    affected = observed = non_null = missing = fragmented_columns = truncated = ambiguous = 0
    for column in profile.columns:
        stats = column.categorical_statistics
        if stats is None:
            continue
        count, seen, groups = _fragmentation(column)
        affected += count
        observed += seen
        non_null += column.non_null_count
        missing += column.missing_count
        truncated += sum(category.value_truncated for category in stats.top_categories)
        labels = Counter(category.value for category in stats.top_categories)
        ambiguous += sum(count for count in labels.values() if count > 1)
        if groups:
            fragmented_columns += 1
            issues.append(
                _issue(
                    "potential_category_fragmentation",
                    Dimension.CONSISTENCY,
                    IssueCategory.CONSISTENCY,
                    Severity.WARNING,
                    column.column_name,
                    f'Column "{column.column_name}" has {groups} '
                    "potentially inconsistent representation groups "
                    f"in the available top categories, involving {count} non-dominant occurrences. "
                    "Case/whitespace similarity does not establish semantic equivalence.",
                    "observed_non_dominant_count",
                    count,
                    "Review category definitions and case/whitespace variants before any changes.",
                    affected_rows=count,
                    affected_percentage=_percent(count, column.non_null_count),
                    affects_score=True,
                )
            )
    return DimensionEvidence(
        affected_count=affected,
        evaluated_count=observed,
        indicators={
            "observed_category_occurrences": observed,
            "categorical_non_null_count": non_null,
            "category_observation_percentage": _percent(observed, non_null),
            "categorical_missing_count": missing,
            "fragmented_columns": fragmented_columns,
            "excluded_truncated_labels": truncated,
            "excluded_ambiguous_labels": ambiguous,
            "constant_columns": len(profile.constant_columns),
        },
        explanation=(
            "Consistency screens only observed, untruncated top-category labels for "
            "potential case/whitespace fragmentation. Coverage is partial; "
            "categorical missingness is scored only under completeness."
        ),
    )


def _outliers(profile: DatasetProfile, issues: list[QualityIssue]) -> DimensionEvidence:
    affected = evaluated = assessed_columns = excluded_identifiers = unavailable_columns = 0
    excluded_context_columns = 0
    for column in profile.columns:
        stats = column.numeric_statistics
        if stats is None:
            continue
        if column.is_potential_identifier:
            excluded_identifiers += 1
            continue
        if column.semantic_type != "numeric":
            excluded_context_columns += 1
            continue
        outliers = stats.outliers
        if outliers is None or outliers.status != "assessed" or outliers.count is None:
            unavailable_columns += 1
            continue
        assessed_columns += 1
        affected += outliers.count
        evaluated += outliers.finite_count
        if outliers.count:
            proportion = _percent(outliers.count, outliers.finite_count)
            issues.append(
                _issue(
                    "potential_statistical_outliers",
                    Dimension.OUTLIER_HEALTH,
                    IssueCategory.OUTLIER,
                    Severity.WARNING if proportion >= OUTLIER_WARNING_PERCENT else Severity.INFO,
                    column.column_name,
                    f'Column "{column.column_name}" has {outliers.count} '
                    f"potential statistical outliers ({proportion:.2f}% of assessed finite values) "
                    f"outside {outliers.multiplier:g}×IQR fences. "
                    + (
                        "Prevalence warrants particular review. "
                        if proportion >= OUTLIER_SUBSTANTIAL_PERCENT
                        else ""
                    )
                    + "These observations may be legitimate, especially in skewed distributions.",
                    "outlier_percentage",
                    proportion,
                    "Investigate distribution shape, domain context, and source records "
                    "before deciding whether treatment is warranted.",
                    threshold=OUTLIER_WARNING_PERCENT,
                    affected_rows=outliers.count,
                    affected_percentage=proportion,
                    affects_score=True,
                )
            )
    return DimensionEvidence(
        affected_count=affected,
        evaluated_count=evaluated,
        indicators={
            "potential_outlier_cells": affected,
            "assessed_numeric_columns": assessed_columns,
            "unassessed_numeric_columns": unavailable_columns,
            "excluded_identifier_columns": excluded_identifiers,
            "excluded_context_columns": excluded_context_columns,
        },
        explanation=(
            "Outlier health measures the share within IQR fences among eligible finite "
            "numeric cells. Small samples, zero-IQR/unavailable fences, and identifiers "
            "are excluded. It measures investigation burden, not invalid data."
        ),
    )


def _schema(profile: DatasetProfile, issues: list[QualityIssue]) -> None:
    unknown_count = sum(
        column.semantic_type == "unknown" and not column.is_all_null and column.non_null_count > 0
        for column in profile.columns
    )
    unknown_percentage = _percent(unknown_count, profile.column_count)
    for column in profile.columns:
        name = column.column_name
        if column.semantic_type == "unknown" and column.non_null_count > 0:
            issues.append(
                _issue(
                    "ambiguous_semantic_type",
                    Dimension.VALIDITY,
                    IssueCategory.SCHEMA,
                    Severity.WARNING
                    if unknown_percentage >= UNKNOWN_WARNING_COLUMN_PERCENT
                    else Severity.INFO,
                    name,
                    f'Column "{name}" could not be confidently assigned a semantic type; '
                    f"{unknown_percentage:.2f}% of columns have non-null ambiguous types.",
                    "unknown_column_percentage",
                    unknown_percentage,
                    "Review source schema and meaning; ambiguity does not establish invalidity.",
                    threshold=UNKNOWN_WARNING_COLUMN_PERCENT,
                )
            )
        if column.numeric_like and not column.is_potential_identifier:
            issues.append(
                _issue(
                    "numeric_like_text",
                    Dimension.VALIDITY,
                    IssueCategory.SCHEMA,
                    Severity.INFO,
                    name,
                    f'Column "{name}" contains numeric-like text; '
                    "no conversion or numeric validity assessment was performed.",
                    "non_null_count",
                    column.non_null_count,
                    "Confirm measurement versus label semantics before proposing type conversion.",
                )
            )
        if column.semantic_type == "datetime_candidate":
            issues.append(
                _issue(
                    "datetime_candidate",
                    Dimension.VALIDITY,
                    IssueCategory.SCHEMA,
                    Severity.INFO,
                    name,
                    f'Column "{name}" contains ISO-date candidates '
                    "but retains its original string representation.",
                    "non_null_count",
                    column.non_null_count,
                    "Confirm date meaning and timezone requirements before proposing conversion.",
                )
            )
        if (
            column.datetime_statistics is not None
            and column.datetime_statistics.warning is not None
        ):
            issues.append(
                _issue(
                    "datetime_uncertainty",
                    Dimension.VALIDITY,
                    IssueCategory.SCHEMA,
                    Severity.WARNING,
                    name,
                    f'Column "{name}" has an incomplete datetime summary: '
                    f"{column.datetime_statistics.warning}.",
                    "non_null_count",
                    column.non_null_count,
                    "Review datetime range and timezone conventions before comparing dates.",
                )
            )
        if column.is_constant and not column.is_all_null:
            issues.append(
                _issue(
                    "constant_column",
                    Dimension.CONSISTENCY,
                    IssueCategory.CONSISTENCY,
                    Severity.INFO,
                    name,
                    f'Column "{name}" contains only one distinct non-null value; '
                    "this may be intentional.",
                    "unique_count",
                    column.unique_count,
                    "Review the column's role; constants are not automatically defects.",
                )
            )
        if column.is_potential_identifier:
            issues.append(
                _issue(
                    "potential_identifier",
                    Dimension.UNIQUENESS,
                    IssueCategory.SCHEMA,
                    Severity.INFO,
                    name,
                    f'Column "{name}" appears to be an identifier. '
                    "This does not reduce quality scores.",
                    "unique_percentage",
                    column.unique_percentage,
                    "Confirm the key's role and uniqueness requirements with the data owner.",
                )
            )
        elif column.is_high_cardinality:
            issues.append(
                _issue(
                    "high_cardinality_context",
                    Dimension.CONSISTENCY,
                    IssueCategory.SCHEMA,
                    Severity.INFO,
                    name,
                    f'Column "{name}" has high cardinality; '
                    "this is contextual information, not a defect.",
                    "unique_count",
                    column.unique_count,
                    "Review cardinality against intended role without assuming a fixed vocabulary.",
                )
            )


def evaluate_rules(
    profile: DatasetProfile,
) -> tuple[dict[Dimension, DimensionEvidence], tuple[QualityIssue, ...]]:
    issues: list[QualityIssue] = []
    evidence = {
        Dimension.COMPLETENESS: _completeness(profile, issues),
        Dimension.UNIQUENESS: _uniqueness(profile, issues),
        Dimension.VALIDITY: _validity(profile, issues),
        Dimension.CONSISTENCY: _consistency(profile, issues),
        Dimension.OUTLIER_HEALTH: _outliers(profile, issues),
    }
    _schema(profile, issues)
    return evidence, tuple(issues)
