"""Bounded finite-JSON EDA contracts."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.profiling.models import (
    CategoryFrequency,
    DatetimeStatistics,
    NumericStatistics,
    SemanticType,
)


class AnalysisModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class EDAOptions(AnalysisModel):
    top_n_categories: int = Field(default=10, ge=1, le=20)
    max_correlation_columns: int = Field(default=100, ge=1, le=100)
    minimum_correlation_pairs: int = Field(default=3, ge=3)
    strong_correlation_threshold: float = Field(default=0.7, gt=0, le=1)
    symmetric_skewness_threshold: float = Field(default=0.5, gt=0)
    dominant_category_percentage: float = Field(default=80, gt=0, le=100)


class DataSource(StrEnum):
    ORIGINAL = "original"
    CLEANED = "cleaned"
    SUPPLIED = "supplied"


class Shape(StrEnum):
    SYMMETRIC = "approximately_symmetric"
    RIGHT = "right_skewed"
    LEFT = "left_skewed"
    CONSTANT = "constant"
    INSUFFICIENT = "insufficient_data"
    UNAVAILABLE = "unavailable"


class NumericAnalysis(AnalysisModel):
    column_name: str
    missing_count: int
    statistics: NumericStatistics
    distribution_shape: Shape
    distribution_basis: str
    quantiles: dict[str, float | None]
    zero_count: int | None
    negative_count: int | None
    positive_count: int | None
    unavailable_reason: str | None = None


class CategoricalAnalysis(AnalysisModel):
    column_name: str
    unique_count: int
    missing_count: int
    non_null_count: int
    top_values: tuple[CategoryFrequency, ...]
    top_category_percentage: float
    omitted_category_count: int


class DatetimeAnalysis(AnalysisModel):
    column_name: str
    missing_count: int
    statistics: DatetimeStatistics


class TextAnalysis(AnalysisModel):
    column_name: str
    non_null_count: int
    missing_count: int
    unique_count: int
    min_length: int | None
    max_length: int | None
    mean_length: float | None
    median_length: float | None
    empty_string_count: int
    whitespace_only_count: int


class Missingness(AnalysisModel):
    column_name: str
    missing_count: int
    missing_percentage: float


class Exclusion(AnalysisModel):
    column_name: str
    reason: str


class CorrelationPair(AnalysisModel):
    column_a: str
    column_b: str
    correlation: float
    pair_count: int
    method: Literal["pearson"] = "pearson"
    strength: Literal["strong"] = "strong"


class Correlations(AnalysisModel):
    columns: tuple[str, ...]
    method: Literal["pearson"] = "pearson"
    matrix: tuple[tuple[float | None, ...], ...]
    pair_counts: tuple[tuple[int, ...], ...]
    strong_pairs: tuple[CorrelationPair, ...]
    excluded_columns: tuple[Exclusion, ...]
    minimum_pairs: int
    unavailable_policy: str = (
        "Null means insufficient pairwise finite observations or zero variance."
    )


class FindingType(StrEnum):
    DISTRIBUTION = "distribution"
    CORRELATION = "correlation"
    CATEGORICAL = "categorical"
    MISSINGNESS = "missingness"
    TEMPORAL = "temporal"
    CARDINALITY = "cardinality"


class Finding(AnalysisModel):
    finding_id: str
    type: FindingType
    severity: Literal["info"] = "info"
    columns: tuple[str, ...]
    message: str
    evidence: dict[str, int | float | str | bool | None]


class EDAReport(AnalysisModel):
    dataset_id: UUID | None
    analysis_version: Literal["phase6-v1"] = "phase6-v1"
    source: DataSource
    options: EDAOptions
    row_count: int
    column_count: int
    feature_types: dict[SemanticType, tuple[str, ...]]
    feature_type_counts: dict[SemanticType, int]
    numeric_text_columns: tuple[str, ...] = ()
    numeric_analysis: tuple[NumericAnalysis, ...]
    categorical_analysis: tuple[CategoricalAnalysis, ...]
    datetime_analysis: tuple[DatetimeAnalysis, ...]
    text_analysis: tuple[TextAnalysis, ...]
    missingness: tuple[Missingness, ...]
    missing_cell_count: int
    duplicate_row_count: int
    correlations: Correlations
    relationships: tuple[CorrelationPair, ...]
    grouped_relationships_status: str = "deferred: numeric Pearson relationships only"
    flags: dict[str, bool]
    findings: tuple[Finding, ...]
    summary: str
    limitations: tuple[str, ...]
