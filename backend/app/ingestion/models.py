"""Immutable ingestion metadata, with internal paths excluded from API models."""

from datetime import datetime
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict

type PreviewValue = str | int | float | bool | None


class DatasetMetadata(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    original_filename: str
    file_extension: str
    file_size_bytes: int
    row_count: int
    column_count: int
    columns: tuple[str, ...]
    created_at: datetime
    selected_sheet: str | None = None


class StoredDataset(DatasetMetadata):
    storage_path: Path


class DatasetPreview(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    columns: tuple[str, ...]
    rows: tuple[tuple[PreviewValue, ...], ...]
    displayed_row_count: int
    total_row_count: int
    truncated_cell_count: int = 0
