"""Saved cleaning contracts; Phase 4 remains the sole execution audit model."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.cleaning.models import CleaningResult

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
CleanedFormat = Literal["csv", "xlsx"]


class ExportModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CleanedRequest(ExportModel):
    expected_plan_hash: Digest


class CleanedDownloadQuery(ExportModel):
    format: CleanedFormat
    execution_id: UUID


class CleanedArtifact(ExportModel):
    format: CleanedFormat
    filename: str
    size_bytes: int = Field(gt=0)
    sha256: Digest


class CleaningExecutionResult(ExportModel):
    dataset_id: UUID
    execution_id: UUID
    status: Literal["not_executed", "completed", "failed", "stale"]
    plan_version: str
    plan_hash: Digest
    source_hash: Digest
    source_artifact: Literal["original"] = "original"
    created_at: datetime | None = None
    actions_proposed: int = Field(ge=0)
    review_actions: int = Field(ge=0)
    abstained_actions: int = Field(ge=0)
    actions_skipped: int = Field(ge=0)
    result: CleaningResult | None = None
    artifacts: tuple[CleanedArtifact, ...] = ()
    warnings: tuple[str, ...] = ()
    error_code: str | None = None
