"""Finite, bounded insight contracts."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.analysis.models import DataSource


class InsightModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class InsightType(StrEnum):
    QUALITY = "data_quality"
    MISSINGNESS = "missingness"
    DISTRIBUTION = "distribution"
    OUTLIER = "outlier"
    CORRELATION = "correlation"
    CATEGORICAL = "categorical"
    TEMPORAL = "temporal"
    CARDINALITY = "cardinality"


class InsightSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    IMPORTANT = "important"


class InsightOptions(InsightModel):
    max_total: int = Field(default=30, ge=0, le=100)
    max_missingness: int = Field(default=10, ge=0, le=100)
    max_distribution: int = Field(default=10, ge=0, le=100)
    max_outlier: int = Field(default=10, ge=0, le=100)
    max_correlation: int = Field(default=10, ge=0, le=100)
    max_categorical: int = Field(default=10, ge=0, le=100)
    max_temporal: int = Field(default=10, ge=0, le=100)
    max_quality: int = Field(default=10, ge=0, le=100)
    max_cardinality: int = Field(default=10, ge=0, le=100)
    llm_enabled: bool = False
    llm_model: str = Field(default="", max_length=200)
    llm_timeout_seconds: float = Field(default=30, gt=0, le=120)
    llm_max_evidence_items: int = Field(default=30, ge=0, le=100)
    llm_max_output_tokens: int = Field(default=4096, ge=128, le=16384)


type Scalar = str | int | float | bool | None


class Insight(InsightModel):
    insight_id: str
    insight_type: InsightType
    severity: InsightSeverity
    title: str
    summary: str
    detailed_explanation: str
    columns: tuple[str, ...]
    evidence: dict[str, Scalar]
    source: str
    evidence_strength: Literal["direct", "derived"] = "direct"
    warnings: tuple[str, ...] = ()
    visualization_ids: tuple[str, ...] = ()
    llm_generated: bool = False


class GenerationMetadata(InsightModel):
    version: Literal["phase8-v1"] = "phase8-v1"
    llm_status: Literal["disabled", "unavailable", "applied", "fallback", "no_evidence"]
    llm_overlay_count: int = Field(default=0, ge=0)
    llm_deferred_count: int = Field(default=0, ge=0)


class InsightReport(InsightModel):
    dataset_id: UUID | None
    source: DataSource
    row_count: int
    column_count: int
    insights: tuple[Insight, ...]
    summary: str
    configuration: InsightOptions
    generation_metadata: GenerationMetadata
    warnings: tuple[str, ...] = ()
    generated_insight_count: int
    omitted_insight_count: int
    omitted_by_type: dict[InsightType, int]
