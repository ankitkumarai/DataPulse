"""Typed configuration loaded from environment variables and a local .env."""

from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.app.insights.models import InsightOptions
from backend.app.reports.models import ReportOptions
from backend.app.visualization.models import IntelligenceOptions, VisualizationOptions

VISUALIZATION_DEFAULTS = VisualizationOptions()

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Environment variables override .env values and development defaults."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = Field(default="DataForge-AI", min_length=1)
    app_env: str = Field(default="development", min_length=1)
    debug: bool = False
    api_host: str = Field(default="127.0.0.1", min_length=1)
    api_port: int = Field(default=8000, ge=1, le=65535)
    max_upload_size_mb: int = Field(default=25, gt=0)
    allowed_file_extensions: list[str] = Field(default_factory=lambda: [".csv", ".xlsx"])
    data_dir: Path = PROJECT_ROOT / "data"
    profile_top_n: int = Field(default=5, ge=1, le=20)
    cleaned_max_rows: int = Field(default=100000, ge=1, le=100000)
    cleaned_max_columns: int = Field(default=100, ge=1, le=100)
    cleaned_max_cells: int = Field(default=1000000, ge=1, le=1000000)
    cleaned_max_file_size_mb: int = Field(default=20, ge=1, le=20)
    ask_max_question_length: int = Field(default=1000, ge=1, le=1000)
    ask_max_rows: int = Field(default=100000, ge=1, le=100000)
    ask_max_columns: int = Field(default=100, ge=1, le=100)
    ask_max_cells: int = Field(default=2000000, ge=1, le=2000000)
    ask_max_groups: int = Field(default=50, ge=1, le=200)
    ask_max_result_rows: int = Field(default=50, ge=1, le=50)
    ask_max_result_bytes: int = Field(default=1048576, ge=1024, le=1048576)
    ask_llm_enabled: bool = False
    ask_llm_model: str = Field(default="", max_length=100)
    ask_llm_timeout_seconds: float = Field(default=10, gt=0, le=30)
    ask_llm_max_output_tokens: int = Field(default=1024, ge=64, le=4096)
    insights_max_total: int = 30
    report_max_schema_columns: int = Field(default=100, ge=0, le=1000)
    report_max_warnings: int = Field(default=100, ge=0, le=1000)
    export_max_pages: int = Field(default=32, ge=1, le=32)
    export_max_file_size_mb: int = Field(default=20, ge=1, le=20)
    export_max_seconds: int = Field(default=60, ge=1, le=120)
    insights_max_missingness: int = 10
    insights_max_distribution: int = 10
    insights_max_outlier: int = 10
    insights_max_correlation: int = 10
    insights_max_categorical: int = 10
    insights_max_temporal: int = 10
    insights_max_quality: int = 10
    insights_max_cardinality: int = 10
    insights_llm_enabled: bool = False
    insights_llm_model: str = ""
    insights_llm_timeout_seconds: float = 30
    insights_llm_max_evidence_items: int = 30
    insights_llm_max_output_tokens: int = 4096
    visualization_max_total_charts: int = VISUALIZATION_DEFAULTS.max_total_charts
    visualization_intelligence: IntelligenceOptions = Field(default_factory=IntelligenceOptions)
    visualization_max_numeric_distribution_charts: int = (
        VISUALIZATION_DEFAULTS.max_numeric_distribution_charts
    )
    visualization_max_categorical_charts: int = VISUALIZATION_DEFAULTS.max_categorical_charts
    visualization_max_scatter_charts: int = VISUALIZATION_DEFAULTS.max_scatter_charts
    visualization_max_datetime_charts: int = VISUALIZATION_DEFAULTS.max_datetime_charts
    visualization_max_missingness_columns: int = VISUALIZATION_DEFAULTS.max_missingness_columns
    visualization_top_n_categories: int = VISUALIZATION_DEFAULTS.top_n_categories
    visualization_max_categories: int = VISUALIZATION_DEFAULTS.max_categories
    visualization_max_label_length: int = VISUALIZATION_DEFAULTS.max_label_length
    visualization_strong_correlation_threshold: float = (
        VISUALIZATION_DEFAULTS.strong_correlation_threshold
    )
    visualization_max_scatter_points: int = VISUALIZATION_DEFAULTS.max_scatter_points
    visualization_min_histogram_bins: int = VISUALIZATION_DEFAULTS.min_histogram_bins
    visualization_max_histogram_bins: int = VISUALIZATION_DEFAULTS.max_histogram_bins
    visualization_max_line_points: int = VISUALIZATION_DEFAULTS.max_line_points
    visualization_max_numeric_measures_per_datetime: int = (
        VISUALIZATION_DEFAULTS.max_numeric_measures_per_datetime
    )
    visualization_max_omitted_charts: int = VISUALIZATION_DEFAULTS.max_omitted_charts
    visualization_minimum_observations: int = VISUALIZATION_DEFAULTS.minimum_observations
    visualization_maximum_missing_percentage: float = (
        VISUALIZATION_DEFAULTS.maximum_missing_percentage
    )
    visualization_near_unique_ratio: float = VISUALIZATION_DEFAULTS.near_unique_ratio

    def visualization_options(self) -> VisualizationOptions:
        return VisualizationOptions.model_validate(
            {
                name: getattr(self, "visualization_" + name)
                for name in VisualizationOptions.model_fields
            }
        )

    def insight_options(self) -> InsightOptions:
        return InsightOptions.model_validate(
            {name: getattr(self, "insights_" + name) for name in InsightOptions.model_fields}
        )

    def report_options(self) -> ReportOptions:
        return ReportOptions(
            max_schema_columns=self.report_max_schema_columns, max_warnings=self.report_max_warnings
        )

    @model_validator(mode="after")
    def validate_visualization_options(self) -> "Settings":
        self.visualization_options()
        self.insight_options()
        return self

    @field_validator("allowed_file_extensions")
    @classmethod
    def validate_extensions(cls, extensions: list[str]) -> list[str]:
        if not extensions or any(extension not in {".csv", ".xlsx"} for extension in extensions):
            raise ValueError("ALLOWED_FILE_EXTENSIONS must be a non-empty subset of .csv and .xlsx")
        return extensions

    @field_validator("data_dir")
    @classmethod
    def resolve_data_dir(cls, value: Path) -> Path:
        return (PROJECT_ROOT / value).resolve()
