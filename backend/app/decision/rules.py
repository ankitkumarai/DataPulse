"""Version 1.0 policy: deterministic evidence-based proposals, never execution."""

from hashlib import sha256

from pydantic import JsonValue

from backend.app.decision.models import Decision, DecisionItem, Evidence, Operation, Priority
from backend.app.profiling.models import ColumnProfile, DatasetProfile
from backend.app.quality.models import DatasetQualityReport, QualityIssue

LOW_PERCENT = 5.0  # Strictly below this threshold is eligible for APPLY.
ABSTAIN_MISSING_PERCENT = 50.0
MIN_OBSERVATIONS = 20


def profile_evidence(
    metric: str, value: int | float | str | bool | None, threshold: int | float | None = None
) -> Evidence:
    return Evidence(source="profile", metric=metric, value=value, threshold=threshold)


def item(
    rule: str,
    column: str | None,
    operation: Operation | None,
    decision: Decision,
    priority: Priority,
    reason: str,
    evidence: tuple[Evidence, ...],
    issues: tuple[QualityIssue, ...],
    parameters: dict[str, JsonValue] | None = None,
) -> DecisionItem:
    # Hash the full column name so IDs remain bounded for Phase 4, including Unicode names.
    scope = "dataset" if column is None else sha256(column.encode("utf-8")).hexdigest()
    return DecisionItem(
        action_id=f"{rule}:{scope}",
        rule_id=rule,
        operation_type=operation,
        column_name=column,
        parameters=parameters or {},
        decision=decision,
        priority=priority,
        reason=reason,
        evidence=evidence,
        issue_ids=tuple(sorted(issue.id for issue in issues)),
    )


def missing_decision(
    column: ColumnProfile, issues: tuple[QualityIssue, ...], duplicate_apply: bool
) -> DecisionItem | None:
    if not column.missing_count:
        return None
    numeric = column.semantic_type == "numeric"
    categorical = column.semantic_type == "categorical"
    operation = Operation.NUMERIC if numeric else Operation.CATEGORICAL if categorical else None
    evidence: tuple[Evidence, ...] = (
        profile_evidence("missing_count", column.missing_count),
        profile_evidence("missing_percentage", column.missing_percentage, LOW_PERCENT),
        profile_evidence("non_null_count", column.non_null_count, MIN_OBSERVATIONS),
        profile_evidence("semantic_type", column.semantic_type),
        Evidence(
            source="policy", metric="abstain_missing_percentage", value=ABSTAIN_MISSING_PERCENT
        ),
    )
    parameters: dict[str, JsonValue] = (
        {"strategy": "median" if numeric else "mode"} if operation else {}
    )
    decision = Decision.REVIEW
    reason = (
        "Missingness warrants review before imputation; filling values can distort distributions."
    )
    eligible = column.non_null_count >= MIN_OBSERVATIONS
    if column.missing_percentage >= ABSTAIN_MISSING_PERCENT:
        decision = Decision.ABSTAIN
        reason = (
            "At least 50% of values are missing; automatic imputation may distort the distribution."
        )
    elif operation is None:
        decision = Decision.ABSTAIN
        reason = (
            "Text, boolean, or datetime missingness has domain-dependent "
            "semantics; no values are invented."
        )
    elif numeric:
        stats = column.numeric_statistics
        usable = stats is not None and stats.median is not None and not stats.unrepresentable_count
        infinity = (
            0 if stats is None else stats.positive_infinity_count + stats.negative_infinity_count
        )
        evidence += (
            profile_evidence("finite_median_available", usable),
            profile_evidence("infinity_count", infinity),
        )
        if not usable:
            decision = Decision.ABSTAIN
            reason = (
                "No safely representable finite median is available; automatic "
                "imputation is unsupported."
            )
        elif infinity:
            eligible = False
            reason = (
                "Infinity replacement changes missingness; reprofile its result before "
                "selecting imputation."
            )
    elif categorical:
        stats_cat = column.categorical_statistics
        unique_mode = stats_cat is not None and stats_cat.mode_is_unique is True
        evidence += (
            profile_evidence(
                "mode_is_unique", None if stats_cat is None else stats_cat.mode_is_unique
            ),
        )
        if not unique_mode:
            eligible = False
            reason = (
                "A unique mode is not established; tied or unavailable mode evidence "
                "requires review."
            )
    if decision != Decision.ABSTAIN:
        if duplicate_apply:
            eligible = False
            reason = (
                "Proposed duplicate removal changes observed frequencies; reprofile "
                "before imputation."
            )
            evidence += (
                Evidence(source="policy", metric="duplicate_apply_precedes_imputation", value=True),
            )
        if eligible and column.missing_percentage < LOW_PERCENT:
            decision = Decision.APPLY
            reason = (
                f"Low missingness ({column.missing_percentage:.2f}%) with at least "
                f"{MIN_OBSERVATIONS} observations supports deterministic "
                f"{'median' if numeric else 'unique-mode'} imputation "
                "in this non-identifier column."
            )
        elif column.non_null_count < MIN_OBSERVATIONS:
            reason = (
                "Too few observed values for automatic imputation; review representativeness first."
            )
    return item(
        "missing",
        column.column_name,
        operation,
        decision,
        Priority.MISSING,
        reason,
        evidence,
        issues,
        parameters,
    )


def column_rules(
    column: ColumnProfile, issues: tuple[QualityIssue, ...], duplicate_apply: bool
) -> list[DecisionItem]:
    name = column.column_name
    found: list[DecisionItem] = []

    def add(
        rule: str,
        operation: Operation | None,
        decision: Decision,
        priority: Priority,
        reason: str,
        evidence: tuple[Evidence, ...],
        parameters: dict[str, JsonValue] | None = None,
    ) -> None:
        found.append(
            item(rule, name, operation, decision, priority, reason, evidence, issues, parameters)
        )

    if (
        column.is_potential_identifier
        or column.semantic_type == "identifier"
        or any(signal in column.identifier_signals for signal in ("name", "uuid_pattern"))
    ):
        add(
            "identifier",
            None,
            Decision.ABSTAIN,
            Priority.SAFETY,
            (
                "Potential identifier detected; transformations or synthesized values "
                "could break referential identity."
            ),
            (
                profile_evidence("is_potential_identifier", column.is_potential_identifier),
                profile_evidence("identifier_signals", ",".join(sorted(column.identifier_signals))),
                profile_evidence("missing_count", column.missing_count),
            ),
        )
        return found
    if column.is_all_null:
        add(
            "all_null",
            Operation.ALL_NULL,
            Decision.REVIEW,
            Priority.SCHEMA,
            "Column contains no observed values, but dropping it changes the dataset schema.",
            (profile_evidence("missing_percentage", column.missing_percentage),),
            {"columns": [name]},
        )
        add(
            "undefined_imputation",
            None,
            Decision.ABSTAIN,
            Priority.MISSING,
            (
                "No observed values exist; neither a median nor a mode can be inferred "
                "without inventing values."
            ),
            (profile_evidence("non_null_count", column.non_null_count),),
        )
        return found
    if column.semantic_type == "unknown":
        add(
            "unknown",
            None,
            Decision.ABSTAIN,
            Priority.SAFETY,
            (
                "Semantic type could not be inferred confidently; automatic semantic "
                "transformation is unsupported."
            ),
            (profile_evidence("semantic_type", column.semantic_type),),
        )
        return found
    if column.is_constant:
        add(
            "constant",
            Operation.CONSTANT,
            Decision.REVIEW,
            Priority.SCHEMA,
            (
                "A constant may be a business attribute, join field, or placeholder; "
                "review before changing schema."
            ),
            (profile_evidence("unique_count", column.unique_count),),
            {"columns": [name]},
        )
        # Do not simultaneously impute/normalize a column proposed for schema review.
        return found
    if column.is_high_cardinality:
        add(
            "cardinality",
            None,
            Decision.ABSTAIN,
            Priority.INFORMATION,
            (
                "High cardinality alone is not bad data; no encoding, bucketing, or "
                "removal is proposed."
            ),
            (
                profile_evidence("is_high_cardinality", True),
                profile_evidence("unique_count", column.unique_count),
            ),
        )
    stats = column.numeric_statistics
    if column.semantic_type == "numeric" and stats is not None:
        if stats.positive_infinity_count or stats.negative_infinity_count:
            add(
                "infinity",
                Operation.INFINITY,
                Decision.APPLY,
                Priority.INFINITY,
                (
                    "Replace native infinities with missing values; reassess resulting "
                    "missingness before imputation."
                ),
                (
                    profile_evidence("positive_infinity_count", stats.positive_infinity_count),
                    profile_evidence("negative_infinity_count", stats.negative_infinity_count),
                ),
                {"policy": "replace_with_nan"},
            )
        if stats.unrepresentable_count:
            add(
                "precision",
                None,
                Decision.ABSTAIN,
                Priority.SAFETY,
                (
                    "Numeric range exceeds profiling precision; statistical "
                    "transformations require review."
                ),
                (profile_evidence("unrepresentable_count", stats.unrepresentable_count),),
            )
        outliers = stats.outliers
        if outliers is not None and outliers.status == "assessed" and outliers.count:
            add(
                "outliers",
                Operation.OUTLIERS,
                Decision.REVIEW,
                Priority.OUTLIERS,
                (
                    "IQR outliers may be legitimate observations. Review context and "
                    "recheck fences after earlier changes; handle infinity first."
                ),
                (
                    profile_evidence("outlier_count", outliers.count),
                    profile_evidence("outlier_percentage", outliers.percentage),
                    profile_evidence("method", outliers.method),
                    profile_evidence("lower_fence", outliers.lower_fence),
                    profile_evidence("upper_fence", outliers.upper_fence),
                ),
                {"allow_identifier": False},
            )
        if stats.skewness is not None and abs(stats.skewness) >= 1:
            add(
                "skewness",
                None,
                Decision.ABSTAIN,
                Priority.INFORMATION,
                (
                    "Skewness describes distribution shape, not dirtiness; no scaling or "
                    "log transformation is proposed."
                ),
                (profile_evidence("skewness", stats.skewness, 1.0),),
            )
    missing = missing_decision(column, issues, duplicate_apply)
    if missing is not None:
        found.append(missing)
    if column.semantic_type in {"text", "categorical"} and column.outer_whitespace_count:
        add(
            "whitespace",
            Operation.WHITESPACE,
            Decision.APPLY,
            Priority.WHITESPACE,
            (
                "Observed outer whitespace can be trimmed without changing case, "
                "punctuation, or internal spacing."
            ),
            (profile_evidence("outer_whitespace_count", column.outer_whitespace_count),),
        )
    if any(issue.id.startswith("potential_category_fragmentation:") for issue in issues):
        add(
            "fragmentation",
            None,
            Decision.ABSTAIN,
            Priority.CATEGORY,
            (
                "Review category representations before normalization; similarity does "
                "not establish semantic equivalence."
            ),
            tuple(
                Evidence(source="quality", metric=issue.metric, value=issue.value)
                for issue in issues
                if issue.id.startswith("potential_category_fragmentation:")
            ),
        )
    if column.numeric_like:
        add(
            "numeric_like",
            Operation.CONVERT_NUMERIC,
            Decision.REVIEW,
            Priority.SCHEMA,
            (
                "Values appear numeric but remain text; confirm measurement semantics "
                "before changing dtype."
            ),
            (
                profile_evidence("numeric_like", True),
                profile_evidence("pandas_dtype", column.pandas_dtype),
            ),
            {"errors": "raise"},
        )
    if column.semantic_type == "datetime_candidate":
        add(
            "datetime",
            Operation.CONVERT_DATETIME,
            Decision.REVIEW,
            Priority.SCHEMA,
            (
                "Date-like text requires review of meaning, exact format, and "
                "timezone. Confirm parameters before execution."
            ),
            (profile_evidence("semantic_type", column.semantic_type),),
            {"errors": "raise", "format": "%Y-%m-%d", "utc": False},
        )
    return found


def evaluate_rules(profile: DatasetProfile, quality: DatasetQualityReport) -> list[DecisionItem]:
    if profile.row_count == 0 or profile.column_count == 0:
        return [
            item(
                "empty",
                None,
                None,
                Decision.ABSTAIN,
                Priority.SAFETY,
                "No observed rows or columns are available; no automatic operations are proposed.",
                (
                    profile_evidence("row_count", profile.row_count),
                    profile_evidence("column_count", profile.column_count),
                ),
                (),
            )
        ]
    found: list[DecisionItem] = []
    duplicate_apply = False
    duplicates = tuple(issue for issue in quality.issues if issue.id == "duplicate_rows:dataset")
    if duplicates:
        duplicate = duplicates[0]
        duplicate_apply = 0 < duplicate.value < LOW_PERCENT
        found.append(
            item(
                "duplicates",
                None,
                Operation.DUPLICATES,
                Decision.APPLY if duplicate_apply else Decision.REVIEW,
                Priority.DUPLICATES,
                (
                    "Exact full-row repetitions below 5% are eligible for removal; "
                    "repeated observations may still be intentional."
                )
                if duplicate_apply
                else (
                    "Removing at least 5% of rows could be substantial; verify whether "
                    "repeated observations are intentional."
                ),
                (
                    Evidence(
                        source="quality",
                        metric="duplicate_row_percentage",
                        value=duplicate.value,
                        threshold=LOW_PERCENT,
                    ),
                    Evidence(
                        source="quality",
                        metric="duplicate_row_count",
                        value=duplicate.affected_rows,
                    ),
                ),
                duplicates,
                {"keep": "first"},
            )
        )
    by_column: dict[str, list[QualityIssue]] = {}
    for issue in quality.issues:
        if issue.column_name is not None:
            by_column.setdefault(issue.column_name, []).append(issue)
    for column in sorted(profile.columns, key=lambda col: col.column_name):
        issues = tuple(sorted(by_column.get(column.column_name, []), key=lambda issue: issue.id))
        found.extend(column_rules(column, issues, duplicate_apply))
    return found
