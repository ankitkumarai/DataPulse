"""JSON-safe profile contracts and explicit heuristic thresholds."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

type SemanticType = Literal[
    "numeric",
    "categorical",
    "boolean",
    "datetime",
    "datetime_candidate",
    "text",
    "identifier",
    "unknown",
]

SEMANTIC_TYPES: tuple[SemanticType, ...] = (
    "numeric",
    "categorical",
    "boolean",
    "datetime",
    "datetime_candidate",
    "text",
    "identifier",
    "unknown",
)


class ProfileModel(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)


class ProfileOptions(ProfileModel):
    top_n: int = Field(default=5, ge=1, le=20)
    category_label_max_length: int = Field(default=64, ge=1, le=128)
    categorical_max_unique: int = Field(default=20, ge=1)
    categorical_max_ratio: float = Field(default=0.2, gt=0, le=1)
    high_cardinality_min_unique: int = Field(default=20, ge=2)
    high_cardinality_min_ratio: float = Field(default=0.9, gt=0, le=1)
    identifier_min_non_null: int = Field(default=3, ge=2)
    identifier_min_unique_ratio: float = Field(default=0.98, gt=0, le=1)
    identifier_min_non_null_ratio: float = Field(default=0.95, gt=0, le=1)
    text_length_threshold: int = Field(default=80, ge=1)


class OutlierStatistics(ProfileModel):
    method: str = "iqr"
    multiplier: float = 1.5
    status: Literal["assessed", "insufficient_data", "zero_iqr", "unrepresentable_fences"]
    finite_count: int
    lower_fence: float | None = None
    upper_fence: float | None = None
    count: int | None = None
    percentage: float | None = None


class NumericStatistics(ProfileModel):
    count: int
    finite_count: int
    positive_infinity_count: int
    negative_infinity_count: int
    unrepresentable_count: int = 0
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    min: float | None = None
    max: float | None = None
    q1: float | None = None
    q3: float | None = None
    iqr: float | None = None
    skewness: float | None = None
    unavailable_metrics: tuple[str, ...] = ()
    outliers: OutlierStatistics | None = None


class CategoryFrequency(ProfileModel):
    value: str
    count: int
    percentage: float
    value_truncated: bool = False


class CategoricalStatistics(ProfileModel):
    mode_is_unique: bool | None = None
    top_value: str | None = None
    top_value_count: int = 0
    top_value_percentage: float = 0
    top_value_truncated: bool = False
    top_categories: tuple[CategoryFrequency, ...] = ()


class TextStatistics(ProfileModel):
    average_length: float | None = None
    minimum_length: int | None = None
    maximum_length: int | None = None


class DatetimeStatistics(ProfileModel):
    count: int
    is_candidate: bool
    minimum_datetime: str | None = None
    maximum_datetime: str | None = None
    date_range_seconds: float | None = None
    warning: str | None = None


class ColumnProfile(ProfileModel):
    outer_whitespace_count: int | None = Field(default=None, ge=0)
    column_name: str
    pandas_dtype: str
    inferred_dtype: str
    semantic_type: SemanticType
    inference_reasons: tuple[str, ...]
    identifier_signals: tuple[str, ...]
    numeric_like: bool
    row_count: int
    missing_count: int
    missing_percentage: float
    non_null_count: int
    unique_count: int
    unique_percentage: float
    is_constant: bool
    is_all_null: bool
    is_potential_identifier: bool
    is_high_cardinality: bool
    numeric_statistics: NumericStatistics | None = None
    categorical_statistics: CategoricalStatistics | None = None
    text_statistics: TextStatistics | None = None
    datetime_statistics: DatetimeStatistics | None = None


class DatasetProfile(ProfileModel):
    dataset_id: UUID
    original_filename: str | None = None
    rule_version: str = "phase2-v1"
    options: ProfileOptions
    row_count: int
    column_count: int
    memory_usage_bytes: int
    columns: tuple[ColumnProfile, ...]
    missing_cell_count: int
    missing_percentage: float
    duplicate_row_count: int
    duplicate_row_percentage: float
    semantic_type_counts: dict[SemanticType, int]
    constant_columns: tuple[str, ...]
    high_cardinality_columns: tuple[str, ...]
    potential_identifier_columns: tuple[str, ...]
    positive_infinity_count: int
    negative_infinity_count: int
