"""Profile once, reuse summaries, and compute only additional analytical metrics."""

import json
from hashlib import sha256
from uuid import UUID

import pandas as pd

from backend.app.analysis.distributions import distribution
from backend.app.analysis.models import (
    CategoricalAnalysis,
    DataSource,
    DatetimeAnalysis,
    EDAOptions,
    EDAReport,
    Exclusion,
    Finding,
    FindingType,
    Missingness,
    NumericAnalysis,
    Shape,
)
from backend.app.analysis.relationships import correlations
from backend.app.analysis.statistics import extra_quantiles, numeric_array, text_analysis
from backend.app.profiling.models import SEMANTIC_TYPES, DatasetProfile, ProfileOptions
from backend.app.profiling.profiler import DatasetProfiler


def finding(
    kind: FindingType,
    columns: tuple[str, ...],
    message: str,
    evidence: dict[str, int | float | str | bool | None],
) -> Finding:
    identity = sha256(json.dumps(columns, ensure_ascii=False).encode()).hexdigest()
    return Finding(
        finding_id=f"{kind.value}:{identity}",
        type=kind,
        columns=columns,
        message=message,
        evidence=evidence,
    )


class EDAEngine:
    def __init__(self, options: EDAOptions | None = None) -> None:
        self.options = options or EDAOptions()

    def analyze(
        self,
        frame: pd.DataFrame,
        *,
        dataset_id: UUID | None = None,
        source: DataSource = DataSource.SUPPLIED,
    ) -> EDAReport:
        return self.analyze_with_profile(frame, dataset_id=dataset_id, source=source)[0]

    def analyze_with_profile(
        self,
        frame: pd.DataFrame,
        *,
        dataset_id: UUID | None = None,
        source: DataSource = DataSource.SUPPLIED,
        profile: DatasetProfile | None = None,
    ) -> tuple[EDAReport, DatasetProfile]:
        """Expose the profile already computed by EDA for downstream evidence consumers."""
        if profile is not None and (
            profile.dataset_id != (dataset_id or UUID(int=0))
            or (profile.row_count, profile.column_count) != frame.shape
            or tuple(c.column_name for c in profile.columns) != tuple(frame.columns)
        ):
            raise ValueError("Supplied profile does not match the dataset")
        if profile is None:
            profile = DatasetProfiler(ProfileOptions(top_n=self.options.top_n_categories)).profile(
                frame, dataset_id=dataset_id or UUID(int=0)
            )
        numeric: list[NumericAnalysis] = []
        categorical: list[CategoricalAnalysis] = []
        dates: list[DatetimeAnalysis] = []
        texts = []
        arrays: dict[str, pd.Series] = {}
        excluded: list[Exclusion] = []
        findings: list[Finding] = []
        for column in sorted(profile.columns, key=lambda col: col.column_name):
            name = column.column_name
            protected = column.is_potential_identifier or any(
                signal in column.identifier_signals for signal in ("name", "uuid_pattern")
            )
            if protected:
                excluded.append(Exclusion(column_name=name, reason="identifier_protection"))
            elif column.semantic_type == "numeric" and column.numeric_statistics is not None:
                stats = column.numeric_statistics
                shape, basis = distribution(stats, self.options)
                quantiles: dict[str, float | None] = {
                    "p01": None,
                    "p05": None,
                    "p95": None,
                    "p99": None,
                }
                zero = negative = positive = None
                reason = None
                if stats.unrepresentable_count:
                    reason = (
                        "Additional numeric analysis unavailable: native values exceed float range."
                    )
                    excluded.append(
                        Exclusion(column_name=name, reason="numeric_representation_limit")
                    )
                else:
                    values = numeric_array(frame[name])
                    quantiles = extra_quantiles(values)
                    zero = int(values.eq(0).sum())
                    negative = int(values.lt(0).sum())
                    positive = int(values.gt(0).sum())
                    if len(arrays) < self.options.max_correlation_columns:
                        arrays[name] = values
                    else:
                        excluded.append(
                            Exclusion(column_name=name, reason="correlation_column_limit")
                        )
                full_quantiles = {
                    **quantiles,
                    "p25": stats.q1,
                    "p50": stats.median,
                    "p75": stats.q3,
                }
                numeric.append(
                    NumericAnalysis(
                        column_name=name,
                        missing_count=column.missing_count,
                        statistics=stats,
                        distribution_shape=shape,
                        distribution_basis=basis,
                        quantiles=dict(sorted(full_quantiles.items())),
                        zero_count=zero,
                        negative_count=negative,
                        positive_count=positive,
                        unavailable_reason=reason,
                    )
                )
                if shape in {Shape.RIGHT, Shape.LEFT, Shape.CONSTANT}:
                    findings.append(
                        finding(
                            FindingType.DISTRIBUTION,
                            (name,),
                            f"Finite observations are described as {shape.value}; "
                            "this is a heuristic, not a quality judgment.",
                            {
                                "skewness": stats.skewness,
                                "finite_count": stats.finite_count,
                                "threshold": self.options.symmetric_skewness_threshold,
                            },
                        )
                    )
            else:
                excluded.append(
                    Exclusion(column_name=name, reason=f"semantic_type:{column.semantic_type}")
                )
            if not protected and column.semantic_type in {"categorical", "boolean"}:
                cat = column.categorical_statistics
                if cat is not None:
                    categorical.append(
                        CategoricalAnalysis(
                            column_name=name,
                            unique_count=column.unique_count,
                            missing_count=column.missing_count,
                            non_null_count=column.non_null_count,
                            top_values=cat.top_categories[: self.options.top_n_categories],
                            top_category_percentage=cat.top_value_percentage,
                            omitted_category_count=max(
                                0,
                                column.unique_count
                                - min(len(cat.top_categories), self.options.top_n_categories),
                            ),
                        )
                    )
                    if (
                        column.non_null_count
                        and cat.top_value_percentage >= self.options.dominant_category_percentage
                    ):
                        findings.append(
                            finding(
                                FindingType.CATEGORICAL,
                                (name,),
                                "The most frequent category accounts for a large share "
                                "of observed values.",
                                {
                                    "top_category_percentage": cat.top_value_percentage,
                                    "threshold": self.options.dominant_category_percentage,
                                },
                            )
                        )
            if (
                not protected
                and column.semantic_type == "datetime"
                and column.datetime_statistics is not None
            ):
                dates.append(
                    DatetimeAnalysis(
                        column_name=name,
                        missing_count=column.missing_count,
                        statistics=column.datetime_statistics,
                    )
                )
            if not protected and column.semantic_type == "text":
                texts.append(text_analysis(frame[name], column))
            if column.missing_count:
                findings.append(
                    finding(
                        FindingType.MISSINGNESS,
                        (name,),
                        "Missing observations remain in this column; no imputation was performed.",
                        {
                            "missing_count": column.missing_count,
                            "missing_percentage": column.missing_percentage,
                        },
                    )
                )
            if column.is_high_cardinality:
                findings.append(
                    finding(
                        FindingType.CARDINALITY,
                        (name,),
                        "Many distinct values are observed; cardinality alone is not a defect.",
                        {
                            "unique_count": column.unique_count,
                            "unique_percentage": column.unique_percentage,
                        },
                    )
                )
        correlation = correlations(arrays, excluded, self.options)
        for pair in correlation.strong_pairs:
            findings.append(
                finding(
                    FindingType.CORRELATION,
                    (pair.column_a, pair.column_b),
                    "Strong statistical association among paired finite observations; "
                    "correlation is not causation.",
                    {
                        "correlation": pair.correlation,
                        "pair_count": pair.pair_count,
                        "threshold": self.options.strong_correlation_threshold,
                    },
                )
            )
        feature_types = {
            kind: tuple(sorted(c.column_name for c in profile.columns if c.semantic_type == kind))
            for kind in SEMANTIC_TYPES
        }
        report = EDAReport(
            dataset_id=dataset_id,
            source=source,
            options=self.options,
            row_count=profile.row_count,
            column_count=profile.column_count,
            feature_types=feature_types,
            feature_type_counts=profile.semantic_type_counts,
            numeric_text_columns=tuple(
                sorted(
                    c.column_name
                    for c in profile.columns
                    if c.numeric_like
                    and not c.is_potential_identifier
                    and not any(s in c.identifier_signals for s in ("name", "uuid_pattern"))
                    and c.semantic_type == "text"
                    and c.inference_reasons == ("numeric_text_not_coerced",)
                )
            ),
            numeric_analysis=tuple(numeric),
            categorical_analysis=tuple(categorical),
            datetime_analysis=tuple(dates),
            text_analysis=tuple(texts),
            missingness=tuple(
                Missingness(
                    column_name=c.column_name,
                    missing_count=c.missing_count,
                    missing_percentage=c.missing_percentage,
                )
                for c in sorted(profile.columns, key=lambda col: col.column_name)
            ),
            missing_cell_count=profile.missing_cell_count,
            duplicate_row_count=profile.duplicate_row_count,
            correlations=correlation,
            relationships=correlation.strong_pairs,
            flags={
                "has_numeric_data": bool(numeric),
                "has_categorical_data": bool(categorical),
                "has_datetime_data": bool(dates),
                "has_text_data": bool(texts),
                "has_missing_values": profile.missing_cell_count > 0,
                "has_strong_correlations": bool(correlation.strong_pairs),
                "has_high_cardinality_columns": bool(profile.high_cardinality_columns),
                "has_potential_identifiers": any(
                    e.reason == "identifier_protection" for e in excluded
                ),
            },
            findings=tuple(sorted(findings, key=lambda f: (f.type.value, f.columns, f.finding_id))),
            summary=(
                f"Analyzed {profile.row_count} rows and {profile.column_count} columns "
                f"from {source.value} data. {len(numeric)} analytical numeric columns "
                f"and {len(correlation.strong_pairs)} strong Pearson pairs. "
                "Descriptive analysis only; no cleaning or causal inference was performed."
            ),
            limitations=(
                "Only bounded category labels are exposed; no raw text or rows are returned.",
                "Date-like strings are not converted; "
                "only native datetimes receive temporal analysis.",
                "Infinity is excluded from temporary calculations, not changed in the dataset.",
                "Pearson uses pairwise finite observations; sample counts may differ by pair.",
                "Grouped categorical/numeric summaries and entropy are deferred.",
                "No charts, significance tests, normality tests, or LLM narratives.",
            ),
        )
        return report, profile
