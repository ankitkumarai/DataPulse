"""Closed analytical DSL and bounded, finite answer contracts."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationInfo,
    field_validator,
    model_validator,
)

from backend.app.visualization.models import ChartSpec, ChartType

type Aggregation = Literal["count", "sum", "mean", "median", "min", "max"]
type Cell = str | int | float | bool | None
Column = Annotated[str, Field(min_length=1, max_length=128, strict=True)]
Limit = Annotated[int, Field(ge=1, le=50, strict=True)]
ConditionValue = Annotated[str, Field(min_length=1, max_length=256, strict=True)]


class AskModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        json_schema_serialization_defaults_required=True,
    )


class AskRequest(AskModel):
    question: str = Field(min_length=1, max_length=1000, strict=True)

    @field_validator("question")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip() or any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise ValueError("A question must contain readable text")
        return value.strip()


class SummaryIntent(AskModel):
    operation: Literal[
        "dataset_summary", "row_count", "duplicate_count", "quality_summary", "eda_summary"
    ]


class MissingIntent(AskModel):
    operation: Literal["missingness"]
    limit: Limit = 10


class ColumnIntent(AskModel):
    operation: Literal["column_summary", "unique_count", "distribution", "outlier_summary"]
    column: Column


class TopIntent(AskModel):
    operation: Literal["top_categories"]
    column: Column
    limit: Limit = 10


class AggregateIntent(AskModel):
    operation: Literal["aggregate"]
    column: Column
    aggregation: Aggregation


class GroupIntent(AskModel):
    operation: Literal["group_aggregate"]
    group_by: Column
    measure: Column
    aggregation: Aggregation
    order: Literal["group", "descending", "ascending"] = "group"
    limit: Limit = 10


class CorrelationIntent(AskModel):
    operation: Literal["correlation"]
    column_a: Column | None = None
    column_b: Column | None = None
    method: Literal["pearson"] = "pearson"
    limit: Limit = 10


class RowExtremumIntent(AskModel):
    operation: Literal["row_extremum"]
    measure: Column
    label: Column | None = None
    direction: Literal["highest", "lowest"]


class RangeCountIntent(AskModel):
    operation: Literal["range_count"]
    column: Column
    minimum: float
    maximum: float

    @field_validator("maximum")
    @classmethod
    def ordered_range(cls, value: float, info: ValidationInfo) -> float:
        minimum = info.data.get("minimum")
        if minimum is not None and value < minimum:
            raise ValueError("maximum must be greater than or equal to minimum")
        return value


class EqualityCondition(AskModel):
    column: Column
    value: ConditionValue


class DistinctValuesIntent(AskModel):
    operation: Literal["distinct_values"]
    column: Column
    limit: Limit = 20


class FilteredCountIntent(AskModel):
    operation: Literal["filtered_count"]
    conditions: tuple[EqualityCondition, ...] = Field(min_length=1, max_length=5)


class FilteredAggregateIntent(AskModel):
    operation: Literal["filtered_aggregate"]
    column: Column
    aggregation: Aggregation
    conditions: tuple[EqualityCondition, ...] = Field(min_length=1, max_length=5)


class ValueCountsIntent(AskModel):
    operation: Literal["value_counts"]
    column: Column
    conditions: tuple[EqualityCondition, ...] = Field(default=(), max_length=5)
    limit: Limit = 20


class GroupRankIntent(AskModel):
    operation: Literal["group_rank"]
    group_by: Column
    conditions: tuple[EqualityCondition, ...] = Field(min_length=1, max_length=5)
    direction: Literal["highest", "lowest"] = "highest"
    limit: Limit = 10


class FilteredPercentageIntent(AskModel):
    operation: Literal["filtered_percentage"]
    conditions: tuple[EqualityCondition, ...] = Field(min_length=1, max_length=5)


class NumericCondition(AskModel):
    column: Column
    comparison: Literal["gt", "ge", "lt", "le"]
    value: float


class ComparisonIntent(AskModel):
    operation: Literal["comparison"]
    mode: Literal[
        "rate",
        "group_rate",
        "group_mean",
        "mean_difference",
        "tied_counts",
        "breakdown",
        "cohort_count",
    ]
    group_by: Column | None = None
    measure: Column | None = None
    event_column: Column | None = None
    event_value: ConditionValue | None = None
    other_value: ConditionValue | None = None
    conditions: tuple[EqualityCondition, ...] = Field(default=(), max_length=5)
    numeric_conditions: tuple[NumericCondition, ...] = Field(default=(), max_length=5)
    groups: tuple[ConditionValue, ...] = Field(default=(), max_length=2)
    direction: Literal["highest", "lowest"] = "highest"

    @model_validator(mode="after")
    def required_fields(self) -> "ComparisonIntent":
        if self.mode not in {"rate", "cohort_count"} and self.group_by is None:
            raise ValueError("A group column is required")
        if self.mode in {"group_mean", "mean_difference"}:
            if self.measure is None:
                raise ValueError("A numeric measure is required")
        elif self.event_column is None or self.event_value is None or self.other_value is None:
            raise ValueError("An explicit binary event is required")
        if self.event_value is not None and self.event_value == self.other_value:
            raise ValueError("Event outcomes must differ")
        if self.mode in {"rate", "cohort_count"} and (self.group_by or self.groups):
            raise ValueError("Scalar cohort operations cannot specify comparison groups")
        if self.mode in {"group_mean", "mean_difference"}:
            if self.event_column or self.event_value or self.other_value:
                raise ValueError("Mean comparisons do not take event fields")
        elif self.measure:
            raise ValueError("Count and rate comparisons do not take a numeric measure")
        if self.mode == "mean_difference" and len(self.groups) != 2:
            raise ValueError("A mean difference requires exactly two groups")
        if self.groups and len(set(v.casefold() for v in self.groups)) != len(self.groups):
            raise ValueError("Comparison groups must be different")
        return self


class ChartIntent(AskModel):
    operation: Literal["visualization_lookup"]
    chart_type: ChartType
    columns: tuple[Column, ...] = Field(default=(), max_length=2)


class CreateChartIntent(AskModel):
    operation: Literal["create_chart"]
    chart_type: Literal["histogram", "box", "bar", "scatter", "line", "pie", "donut", "area"]
    x_column: Column
    y_column: Column | None = None
    aggregation: Literal["count", "sum", "mean", "median", "min", "max"] | None = None


type AskIntent = Annotated[
    SummaryIntent
    | MissingIntent
    | ColumnIntent
    | TopIntent
    | AggregateIntent
    | GroupIntent
    | CorrelationIntent
    | RowExtremumIntent
    | RangeCountIntent
    | DistinctValuesIntent
    | FilteredCountIntent
    | FilteredAggregateIntent
    | ValueCountsIntent
    | GroupRankIntent
    | FilteredPercentageIntent
    | ChartIntent
    | CreateChartIntent
    | ComparisonIntent,
    Field(discriminator="operation"),
]
INTENT: TypeAdapter[AskIntent] = TypeAdapter(AskIntent)


class AskOptions(AskModel):
    max_question_length: int = Field(default=1000, ge=1, le=1000)
    max_rows: int = Field(default=100000, ge=1, le=100000)
    max_columns: int = Field(default=100, ge=1, le=100)
    max_cells: int = Field(default=2000000, ge=1, le=2000000)
    max_groups: int = Field(default=50, ge=1, le=200)
    max_result_rows: int = Field(default=50, ge=1, le=50)
    max_result_bytes: int = Field(default=1048576, ge=1024, le=1048576)
    llm_enabled: bool = False
    llm_model: str = Field(default="", max_length=100)
    llm_timeout_seconds: float = Field(default=10, gt=0, le=30)
    llm_max_output_tokens: int = Field(default=1024, ge=64, le=4096)


class Evidence(AskModel):
    source: Literal["profile", "quality", "eda", "visualization", "dataset_computation"]
    dataset_id: UUID
    columns: tuple[str, ...] = Field(default=(), max_length=100)
    operation: str
    description: str
    valid_observations: int | None = None
    artifact_version: str


class AnswerTable(AskModel):
    columns: tuple[str, ...] = Field(min_length=1, max_length=8)
    rows: tuple[tuple[Cell, ...], ...] = Field(default=(), max_length=50)


class ExecutionMetadata(AskModel):
    source: Literal["original"] = "original"
    parser: Literal["deterministic", "provider", "none"] = "none"
    provider_status: str = "disabled"
    narrative_status: str = "not_requested"
    truncated: bool = False
    ask_version: Literal["phase13-v1"] = "phase13-v1"


class AskResult(AskModel):
    dataset_id: UUID
    question: str = Field(max_length=1000)
    status: Literal["success", "unsupported", "clarification", "error"]
    answer_type: Literal[
        "scalar", "table", "chart", "summary", "unsupported", "clarification", "error"
    ]
    summary: str = Field(max_length=2000)
    intent: AskIntent | None = None
    values: dict[str, Cell] = Field(default_factory=dict, max_length=20)
    table: AnswerTable | None = None
    chart: ChartSpec | None = None
    evidence: tuple[Evidence, ...] = Field(default=(), max_length=10)
    warnings: tuple[str, ...] = Field(default=(), max_length=10)
    clarification_options: tuple[str, ...] = Field(default=(), max_length=4)
    error_code: str | None = None
    execution_metadata: ExecutionMetadata = Field(default_factory=ExecutionMetadata)
