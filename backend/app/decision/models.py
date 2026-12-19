"""Explainable decision contracts and explicit Phase 4 plan conversion."""

from enum import IntEnum, StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from backend.app.cleaning.models import CleaningPlan as ExecutionPlan


class Decision(StrEnum):
    APPLY = "apply"
    REVIEW = "review"
    ABSTAIN = "abstain"


class Operation(StrEnum):
    DUPLICATES = "remove_duplicates"
    ALL_NULL = "drop_all_null_columns"
    CONSTANT = "drop_constant_columns"
    NUMERIC = "impute_numeric"
    CATEGORICAL = "impute_categorical"
    WHITESPACE = "normalize_whitespace"
    CONVERT_NUMERIC = "convert_numeric_like"
    CONVERT_DATETIME = "convert_datetime"
    INFINITY = "handle_infinity"
    OUTLIERS = "clip_outliers"


class Priority(IntEnum):
    SAFETY = 0
    DUPLICATES = 10
    INFINITY = 20
    MISSING = 30
    WHITESPACE = 40
    SCHEMA = 50
    CATEGORY = 60
    OUTLIERS = 70
    INFORMATION = 80


class DecisionModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Evidence(DecisionModel):
    source: Literal["profile", "quality", "policy"]
    metric: str
    value: int | float | str | bool | None
    threshold: int | float | None = None


class DecisionItem(DecisionModel):
    action_id: str
    rule_id: str
    operation_type: Operation | None
    column_name: str | None
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    decision: Decision
    reason: str = Field(min_length=1)
    evidence: tuple[Evidence, ...] = Field(min_length=1)
    issue_ids: tuple[str, ...] = ()
    priority: Priority

    def execution_spec(self) -> dict[str, JsonValue]:
        spec: dict[str, JsonValue] = {
            "operation_id": self.action_id,
            "operation_type": self.operation_type,
            "reason": self.reason,
            "parameters": self.parameters,
        }
        if self.operation_type not in {
            Operation.DUPLICATES,
            Operation.ALL_NULL,
            Operation.CONSTANT,
        }:
            spec["column_name"] = self.column_name
        return spec

    @model_validator(mode="after")
    def valid_operation(self) -> "DecisionItem":
        if self.decision == Decision.APPLY and self.operation_type is None:
            raise ValueError("APPLY requires a supported operation")
        if self.operation_type is not None:
            ExecutionPlan.model_validate({"operations": [self.execution_spec()]})
        elif self.parameters:
            raise ValueError("Informational decisions cannot have execution parameters")
        return self


def item_order(item: DecisionItem) -> tuple[int, str, str]:
    return int(item.priority), item.column_name or "", item.action_id


class CleaningPlan(DecisionModel):
    dataset_id: UUID
    plan_version: Literal["1.0"] = "1.0"
    profile_rule_version: str
    quality_rule_version: str
    actions: tuple[DecisionItem, ...]
    review_items: tuple[DecisionItem, ...]
    abstentions: tuple[DecisionItem, ...]
    summary: str

    @model_validator(mode="after")
    def valid_groups(self) -> "CleaningPlan":
        ids: list[str] = []
        for items, decision in (
            (self.actions, Decision.APPLY),
            (self.review_items, Decision.REVIEW),
            (self.abstentions, Decision.ABSTAIN),
        ):
            if any(item.decision != decision for item in items):
                raise ValueError("Decision does not match its plan group")
            if items != tuple(sorted(items, key=item_order)):
                raise ValueError("Plan items must follow deterministic priority order")
            ids.extend(item.action_id for item in items)
        if len(set(ids)) != len(ids):
            raise ValueError("Action IDs must be unique")
        return self

    def to_execution_plan(self) -> ExecutionPlan:
        """Explicitly export APPLY specifications; never execute or approve review items."""
        return ExecutionPlan.model_validate(
            {"operations": [item.execution_spec() for item in self.actions]}
        )
