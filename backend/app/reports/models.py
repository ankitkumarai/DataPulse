"""Versioned report sections; upstream artifacts are embedded exactly once."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from backend.app.analysis.models import DataSource, EDAReport
from backend.app.cleaning.models import CleaningResult
from backend.app.decision.models import CleaningPlan
from backend.app.insights.models import InsightReport
from backend.app.profiling.models import SemanticType
from backend.app.quality.models import DatasetQualityReport
from backend.app.visualization.models import VisualizationReport

SECTION_ORDER = (
    "dataset",
    "schema_profile",
    "quality",
    "cleaning",
    "eda",
    "visualizations",
    "insights",
    "summary",
    "warnings",
    "limitations",
)


class ReportModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class ReportOptions(ReportModel):
    max_schema_columns: int = Field(default=100, ge=0, le=1000)
    max_warnings: int = Field(default=100, ge=0, le=1000)


class DatasetOverview(ReportModel):
    dataset_id: UUID
    source: DataSource
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)
    memory_usage_bytes: int = Field(ge=0)
    duplicate_row_count: int = Field(ge=0)
    duplicate_row_percentage: float = Field(ge=0, le=100)
    missing_cell_count: int = Field(ge=0)
    columns_with_missingness: int = Field(ge=0)


class SchemaColumn(ReportModel):
    column_name: str
    pandas_dtype: str
    semantic_type: SemanticType
    missing_count: int = Field(ge=0)
    missing_percentage: float = Field(ge=0, le=100)
    unique_count: int = Field(ge=0)
    unique_percentage: float = Field(ge=0, le=100)
    is_constant: bool
    is_potential_identifier: bool
    is_high_cardinality: bool


class SchemaSection(ReportModel):
    columns: tuple[SchemaColumn, ...]
    omitted_column_count: int = Field(ge=0)
    profile_rule_version: str


class CleaningSection(ReportModel):
    proposed_plan: CleaningPlan | None
    proposed_plan_source: DataSource | None
    execution_status: Literal["not_available", "executed"]
    execution_reason: Literal["execution_artifact_not_supplied"] | None
    execution_result: CleaningResult | None
    proposed_action_count: int = Field(ge=0)
    executed_action_count: int = Field(ge=0)
    cleaning_summary: str


class ReportWarning(ReportModel):
    category: Literal[
        "data_quality",
        "insufficient_data",
        "analysis_omitted",
        "visualization_omitted",
        "llm_unavailable",
        "cleaning",
        "configuration",
    ]
    source: str
    code: str
    message: str = Field(max_length=500)


class Limitation(ReportModel):
    code: str
    description: str


class SectionAvailability(ReportModel):
    section: str
    status: Literal["available", "empty", "not_available"]
    reason: str | None = None


class ReportMetadata(ReportModel):
    section_order: tuple[str, ...] = SECTION_ORDER
    generated_from: tuple[str, ...]
    availability: tuple[SectionAvailability, ...]
    engine_versions: dict[str, str]
    configuration: dict[str, JsonValue]
    omitted_warning_count: int = Field(ge=0)
    report_options: ReportOptions
    timestamp_policy: Literal["generated_at_excluded_from_content_identity"] = (
        "generated_at_excluded_from_content_identity"
    )


class Report(ReportModel):
    report_id: str
    dataset_id: UUID
    generated_at: datetime
    report_version: Literal["1.0"] = "1.0"
    dataset: DatasetOverview
    schema_profile: SchemaSection
    quality: DatasetQualityReport | None
    cleaning: CleaningSection
    eda: EDAReport | None
    visualizations: VisualizationReport | None
    insights: InsightReport | None
    summary: str
    warnings: tuple[ReportWarning, ...]
    limitations: tuple[Limitation, ...]
    metadata: ReportMetadata
