"""Versioned, finite JSON evaluation results."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    case_id: str
    component: str
    dataset: str
    status: Literal["pass", "fail", "skip", "warning"]
    expected: Any = None
    actual: Any = None
    metric: str = "exact"
    tolerance: float = 0
    absolute_error: float | None = None
    relative_error: float | None = None
    error: str | None = None
    failure_class: str | None = None


class EvaluationRun(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    run_id: str
    version: str
    corpus_sha256: str
    started_at: datetime
    finished_at: datetime
    environment: dict[str, str]
    datasets: list[str]
    cases: list[Case]
    metrics: dict[str, Any] = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)
