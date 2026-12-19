"""Finite, bounded visualization contracts and centralized defaults."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from backend.app.analysis.models import DataSource


class VisualizationModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class AnalyticalIntent(StrEnum):
    COMPOSITION = "composition"
    COMPARISON = "comparison"
    DISTRIBUTION = "distribution"
    RELATIONSHIP = "relationship"
    CORRELATION = "correlation"
    TREND = "trend"
    CUMULATIVE_CHANGE = "cumulative_change"
    MISSINGNESS = "missingness"
    OUTLIER_ANALYSIS = "outlier_analysis"
    RANKING = "ranking"


class IntelligenceOptions(VisualizationModel):
    max_candidates: int = Field(default=100, ge=1, le=500)
    max_composition_charts: int = Field(default=3, ge=0, le=10)
    max_aggregate_charts: int = Field(default=4, ge=0, le=20)
    max_box_charts: int = Field(default=3, ge=0, le=20)
    max_area_charts: int = Field(default=2, ge=0, le=10)
    max_heatmap_columns: int = Field(default=12, ge=3, le=30)
    max_scatter_pairs: int = Field(default=100, ge=0, le=4950)
    composition_max_categories: int = Field(default=6, ge=2, le=10)
    composition_max_dominance: float = Field(default=90, gt=50, le=100)
    composition_style: Literal["pie", "donut"] = "donut"
    enable_area: bool = True
    enable_heatmap: bool = True
    numeric_text_views: bool = True
    diversity_targets: tuple[AnalyticalIntent, ...] = tuple(AnalyticalIntent)


class VisualizationOptions(VisualizationModel):
    max_total_charts: int = Field(default=20, ge=0, le=100)
    intelligence: IntelligenceOptions = Field(default_factory=IntelligenceOptions)
    max_numeric_distribution_charts: int = Field(default=10, ge=0, le=100)
    max_categorical_charts: int = Field(default=10, ge=0, le=100)
    max_scatter_charts: int = Field(default=10, ge=0, le=100)
    max_datetime_charts: int = Field(default=10, ge=0, le=100)
    max_missingness_columns: int = Field(default=30, ge=1, le=100)
    top_n_categories: int = Field(default=10, ge=1, le=20)
    max_categories: int = Field(default=20, ge=2, le=100)
    max_label_length: int = Field(default=64, ge=8, le=128)
    strong_correlation_threshold: float = Field(default=0.7, gt=0, le=1)
    max_scatter_points: int = Field(default=5000, ge=2, le=10000)
    min_histogram_bins: int = Field(default=5, ge=2, le=100)
    max_histogram_bins: int = Field(default=50, ge=2, le=100)
    max_line_points: int = Field(default=5000, ge=2, le=10000)
    max_numeric_measures_per_datetime: int = Field(default=5, ge=1, le=20)
    max_omitted_charts: int = Field(default=100, ge=0, le=200)
    minimum_observations: int = Field(default=3, ge=3)
    maximum_missing_percentage: float = Field(default=80, gt=0, le=100)
    near_unique_ratio: float = Field(default=0.9, gt=0, le=1)

    @model_validator(mode="after")
    def coherent_limits(self) -> "VisualizationOptions":
        if self.min_histogram_bins > self.max_histogram_bins:
            raise ValueError("Minimum histogram bins cannot exceed maximum bins")
        if self.top_n_categories > self.max_categories:
            raise ValueError("Top-N categories cannot exceed maximum categories")
        return self


class ChartType(StrEnum):
    HISTOGRAM = "histogram"
    BOX = "box"
    BAR = "bar"
    SCATTER = "scatter"
    LINE = "line"
    MISSINGNESS = "missingness_bar"
    PIE = "pie"
    DONUT = "donut"
    AREA = "area"
    CORRELATION_HEATMAP = "correlation_heatmap"


class Sampling(VisualizationModel):
    sampling_applied: bool = False
    sampling_method: Literal["none", "evenly_spaced_positions"] = "none"
    population_size: int
    sample_size: int


class ChartSpec(VisualizationModel):
    chart_id: str
    chart_type: ChartType
    title: str
    description: str
    reason: str
    priority: int
    intent: AnalyticalIntent | None = None
    selection_reason: str = ""
    selection_score: float = 0
    x_column: str | None
    y_column: str | None
    color_column: str | None = None
    aggregation: str | None
    data_columns: tuple[str, ...]
    evidence: dict[str, JsonValue]
    warnings: tuple[str, ...]
    sampling: Sampling
    plotly_spec: dict[str, JsonValue]


class OmittedChart(VisualizationModel):
    chart_type: ChartType | None
    data_columns: tuple[str, ...]
    reason: str


class VisualizationReport(VisualizationModel):
    dataset_id: UUID | None
    source: DataSource
    visualization_version: Literal["phase7-v1", "intelligence-v1"] = "intelligence-v1"
    row_count: int
    column_count: int
    charts: tuple[ChartSpec, ...]
    generated_chart_count: int
    retained_candidate_count: int = 0
    omitted_charts: tuple[OmittedChart, ...]
    omitted_chart_count: int
    omitted_details_truncated: int
    configuration: VisualizationOptions
    summary: str
