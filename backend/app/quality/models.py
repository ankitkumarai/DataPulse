"""Typed, finite-JSON quality reports and score evidence."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Dimension(StrEnum):
    COMPLETENESS = "completeness"
    UNIQUENESS = "uniqueness"
    VALIDITY = "validity"
    CONSISTENCY = "consistency"
    OUTLIER_HEALTH = "outlier_health"


class Severity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class IssueCategory(StrEnum):
    COMPLETENESS = "completeness"
    UNIQUENESS = "uniqueness"
    VALIDITY = "validity"
    CONSISTENCY = "consistency"
    OUTLIER = "outlier"
    SCHEMA = "schema"


class ScoreStatus(StrEnum):
    EXCELLENT = "excellent"
    GOOD = "good"
    NEEDS_ATTENTION = "needs_attention"
    POOR = "poor"
    CRITICAL = "critical"
    NOT_ASSESSED = "not_assessed"


class QualityModel(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)


class QualityIssue(QualityModel):
    id: str
    dimension: Dimension
    category: IssueCategory
    severity: Severity
    title: str
    message: str
    column_name: str | None
    metric: str
    value: int | float
    threshold: float | None = None
    affected_rows: int | None = Field(default=None, ge=0)
    affected_percentage: float | None = Field(default=None, ge=0, le=100)
    affects_score: bool = False
    recommendation: str


class Recommendation(QualityModel):
    issue_id: str
    severity: Severity
    message: str


class DimensionEvidence(QualityModel):
    affected_count: int = Field(ge=0)
    evaluated_count: int = Field(ge=0)
    indicators: dict[str, int | float | str | None]
    explanation: str


class DimensionScore(QualityModel):
    dimension: Dimension
    score: float | None = Field(ge=0, le=100)
    status: ScoreStatus
    weight: float
    effective_weight: float
    formula: str
    explanation: str
    indicators: dict[str, int | float | str | None]
    issue_count: int


class DatasetQualityReport(QualityModel):
    dataset_id: UUID
    rule_version: str = "phase3-v1"
    profile_rule_version: str
    overall_score: float | None = Field(ge=0, le=100)
    overall_status: ScoreStatus
    overall_formula: str
    assessed_dimension_count: int
    dimensions: tuple[DimensionScore, ...]
    issues: tuple[QualityIssue, ...]
    recommendations: tuple[Recommendation, ...]
    total_issues: int
    critical_issue_count: int
    warning_issue_count: int
    info_issue_count: int
    summary: str
