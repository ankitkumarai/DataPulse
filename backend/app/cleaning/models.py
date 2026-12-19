"""Validated operation plans, safe public audits, and separate internal output."""

from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class CleaningModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class EmptyParameters(CleaningModel):
    pass


class DuplicateParameters(CleaningModel):
    keep: Literal["first", "last"] = "first"


class DropParameters(CleaningModel):
    columns: tuple[str, ...] | None = None

    @model_validator(mode="after")
    def unique_columns(self) -> "DropParameters":
        if self.columns is not None and (
            not self.columns or len(set(self.columns)) != len(self.columns)
        ):
            raise ValueError("columns must be a non-empty unique list when supplied")
        return self


class MissingParameters(CleaningModel):
    tokens: tuple[str, ...] = ("", "NA", "N/A", "na", "n/a", "NULL", "null", "None", "none")
    strip: bool = True


class NumericImputationParameters(CleaningModel):
    strategy: Literal["median", "mean"] = "median"


class CategoricalImputationParameters(CleaningModel):
    strategy: Literal["mode"] = "mode"


class ConversionParameters(CleaningModel):
    errors: Literal["raise", "coerce"] = "raise"


class DatetimeParameters(ConversionParameters):
    format: Literal["%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"] = (
        "%Y-%m-%d"
    )
    utc: bool = False

    @model_validator(mode="after")
    def explicit_timezone(self) -> "DatetimeParameters":
        if "%z" in self.format and not self.utc:
            raise ValueError("Offset formats require utc=true for deterministic timezone handling")
        return self


class InfinityParameters(CleaningModel):
    policy: Literal["replace_with_nan"] = "replace_with_nan"


class OutlierParameters(CleaningModel):
    allow_identifier: bool = False


class OperationBase(CleaningModel):
    operation_id: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=500)


class ColumnOperation(OperationBase):
    column_name: str = Field(min_length=1)


class RemoveDuplicates(OperationBase):
    operation_type: Literal["remove_duplicates"]
    parameters: DuplicateParameters = Field(default_factory=DuplicateParameters)


class DropColumns(OperationBase):
    operation_type: Literal["drop_all_null_columns", "drop_constant_columns"]
    parameters: DropParameters = Field(default_factory=DropParameters)


class NormalizeWhitespace(ColumnOperation):
    operation_type: Literal["normalize_whitespace"]
    parameters: EmptyParameters = Field(default_factory=EmptyParameters)


class StandardizeMissing(ColumnOperation):
    operation_type: Literal["standardize_missing_values"]
    parameters: MissingParameters = Field(default_factory=MissingParameters)


class ImputeNumeric(ColumnOperation):
    operation_type: Literal["impute_numeric"]
    parameters: NumericImputationParameters = Field(default_factory=NumericImputationParameters)


class ImputeCategorical(ColumnOperation):
    operation_type: Literal["impute_categorical"]
    parameters: CategoricalImputationParameters = Field(
        default_factory=CategoricalImputationParameters
    )


class ConvertNumeric(ColumnOperation):
    operation_type: Literal["convert_numeric_like"]
    parameters: ConversionParameters = Field(default_factory=ConversionParameters)


class ConvertDatetime(ColumnOperation):
    operation_type: Literal["convert_datetime"]
    parameters: DatetimeParameters = Field(default_factory=DatetimeParameters)


class HandleInfinity(ColumnOperation):
    operation_type: Literal["handle_infinity"]
    parameters: InfinityParameters = Field(default_factory=InfinityParameters)


class HandleOutliers(ColumnOperation):
    operation_type: Literal["clip_outliers", "remove_outlier_rows"]
    parameters: OutlierParameters = Field(default_factory=OutlierParameters)


type OperationSpec = Annotated[
    RemoveDuplicates
    | DropColumns
    | NormalizeWhitespace
    | StandardizeMissing
    | ImputeNumeric
    | ImputeCategorical
    | ConvertNumeric
    | ConvertDatetime
    | HandleInfinity
    | HandleOutliers,
    Field(discriminator="operation_type"),
]


class CleaningPlan(CleaningModel):
    operations: tuple[OperationSpec, ...] = Field(default=(), max_length=100)

    @model_validator(mode="after")
    def unique_ids(self) -> "CleaningPlan":
        ids = [operation.operation_id for operation in self.operations]
        if len(ids) != len(set(ids)):
            raise ValueError("operation_id values must be unique within a plan")
        return self


class ValidationCheck(CleaningModel):
    name: str
    passed: bool


class CleaningValidationResult(CleaningModel):
    passed: bool
    checks: tuple[ValidationCheck, ...]
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class AuditRecord(CleaningModel):
    operation_id: str
    operation_type: str
    column_name: str | None
    parameters: dict[str, JsonValue]
    reason: str
    rows_before: int
    rows_after: int
    columns_before: int
    columns_after: int
    rows_affected: int
    cells_changed: int
    rows_removed: int
    percentage_removed: float
    columns_affected: tuple[str, ...]
    columns_removed: tuple[str, ...]
    before_missing: int
    after_missing: int
    dtype_before: dict[str, str]
    dtype_after: dict[str, str]
    details: dict[str, JsonValue]
    validation: CleaningValidationResult


class CleaningResult(CleaningModel):
    dataset_id: UUID | None
    engine_version: str = "phase4-v1"
    persisted: bool = False
    original_row_count: int
    cleaned_row_count: int
    original_column_count: int
    cleaned_column_count: int
    operations_applied: int
    rows_removed: int
    columns_removed: tuple[str, ...]
    audit_log: tuple[AuditRecord, ...]
    validation_result: CleaningValidationResult


@dataclass(frozen=True)
class CleaningOutput:
    metadata: CleaningResult
    cleaned_dataframe: pd.DataFrame
