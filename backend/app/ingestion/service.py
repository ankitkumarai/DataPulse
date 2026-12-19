"""Ingestion orchestration with bounded copying and UUID-only original storage."""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time
from math import isfinite
from numbers import Integral, Real
from pathlib import Path
from threading import RLock
from typing import BinaryIO
from uuid import UUID, uuid4

import pandas as pd
from pydantic import ValidationError

from backend.app.core.config import Settings
from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.loaders import load_dataset
from backend.app.ingestion.models import (
    DatasetMetadata,
    DatasetPreview,
    PreviewValue,
    StoredDataset,
)
from backend.app.ingestion.registry import DatasetRegistry
from backend.app.ingestion.validators import validate_filename

logger = logging.getLogger(__name__)
CHUNK_SIZE = 64 * 1024
METADATA_NAME = "metadata.json"
METADATA_TEMP_NAME = "metadata.tmp"
PREVIEW_ROW_LIMIT = 5
PREVIEW_CELL_CHAR_LIMIT = 200


def _preview_value(value: object) -> tuple[PreviewValue, bool]:
    # DataFrame cells are scalars here; pandas' public typing omits the broad scalar overload.
    if value is None or bool(pd.isna(value)):  # type: ignore[call-overload]
        return None, False
    if isinstance(value, (datetime, date, time)):
        return value.isoformat(), False
    if isinstance(value, bool):
        return value, False
    if isinstance(value, Integral):
        return int(value), False
    if isinstance(value, Real):
        number = float(value)
        return (number, False) if isfinite(number) else (None, False)
    text = str(value)
    if len(text) > PREVIEW_CELL_CHAR_LIMIT:
        return text[: PREVIEW_CELL_CHAR_LIMIT - 1] + "…", True
    return text, False


class DatasetService:
    def __init__(self, settings: Settings, registry: DatasetRegistry) -> None:
        self.upload_root = (settings.data_dir / "uploads").resolve()
        self._max_bytes = settings.max_upload_size_mb * 1024 * 1024
        self._extensions = list(settings.allowed_file_extensions)
        self._registry = registry
        # Keep reload/delete and upload/register atomic within this single process.
        self._lock = RLock()
        self._restore_registry()

    def _metadata_path(self, dataset_id: UUID, temporary: bool = False) -> Path:
        name = METADATA_TEMP_NAME if temporary else METADATA_NAME
        path = self.upload_root / str(dataset_id) / name
        if path.is_symlink() or path.resolve() != path:
            raise IngestionError("storage_error", "Unsafe dataset storage location.", 500)
        return path

    def _write_metadata(self, dataset: StoredDataset) -> None:
        temporary = self._metadata_path(dataset.dataset_id, temporary=True)
        destination = self._metadata_path(dataset.dataset_id)
        metadata = DatasetMetadata.model_validate(
            dataset.model_dump(exclude={"storage_path"})
        ).model_dump_json()
        try:
            temporary.write_text(metadata, encoding="utf-8")
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    def _restore_registry(self) -> None:
        if not self.upload_root.exists():
            return
        if (
            self.upload_root.is_symlink()
            or self.upload_root.is_junction()
            or self.upload_root.resolve() != self.upload_root
        ):
            raise IngestionError("storage_error", "Unsafe dataset storage location.", 500)
        for directory in self.upload_root.iterdir():
            try:
                dataset_id = UUID(directory.name)
                if str(dataset_id) != directory.name or not directory.is_dir():
                    continue
                metadata_path = self._metadata_path(dataset_id)
                if not metadata_path.is_file():
                    continue
                metadata = DatasetMetadata.model_validate_json(
                    metadata_path.read_text(encoding="utf-8")
                )
                if metadata.dataset_id != dataset_id:
                    continue
                validate_filename(metadata.original_filename, self._extensions)
                storage_path = self._path(dataset_id, metadata.file_extension)
                if (
                    not storage_path.is_file()
                    or storage_path.stat().st_size != metadata.file_size_bytes
                ):
                    continue
                self._registry.register(
                    StoredDataset(**metadata.model_dump(), storage_path=storage_path)
                )
            except (OSError, ValueError, ValidationError, IngestionError):
                logger.warning("Skipped invalid persisted dataset metadata")

    def _path(self, dataset_id: UUID, extension: str) -> Path:
        if extension not in {".csv", ".xlsx"}:
            raise IngestionError("storage_error", "Invalid dataset storage location.", 500)
        directory = self.upload_root / str(dataset_id)
        path = directory / ("original" + extension)
        for candidate in (self.upload_root, directory, path):
            if (
                candidate.is_symlink()
                or candidate.is_junction()
                or candidate.resolve() != candidate
            ):
                raise IngestionError("storage_error", "Unsafe dataset storage location.", 500)
        return path

    def _stored_path(self, dataset: StoredDataset) -> Path:
        path = self._path(dataset.dataset_id, dataset.file_extension)
        if dataset.storage_path != path:
            raise IngestionError("storage_error", "Invalid dataset storage location.", 500)
        return path

    def ingest(self, source: BinaryIO, filename: str | None) -> StoredDataset:
        original_filename, extension = validate_filename(filename, self._extensions)
        dataset_id = uuid4()
        with self._lock:
            path = self._path(dataset_id, extension)
            created = False
            registered = False
            try:
                self.upload_root.mkdir(parents=True, exist_ok=True)
                path.parent.mkdir()
                created = True
                size = 0
                with path.open("xb") as destination:
                    while chunk := source.read(min(CHUNK_SIZE, self._max_bytes - size + 1)):
                        size += len(chunk)
                        if size > self._max_bytes:
                            raise IngestionError(
                                "file_too_large",
                                f"The uploaded file exceeds the {self._max_bytes // (1024 * 1024)} "
                                "MB upload limit.",
                                413,
                            )
                        destination.write(chunk)
                if size == 0:
                    raise IngestionError("empty_dataset", "The uploaded file is empty.")
                loaded = load_dataset(path, extension)
                dataset = StoredDataset(
                    dataset_id=dataset_id,
                    original_filename=original_filename,
                    file_extension=extension,
                    file_size_bytes=size,
                    row_count=len(loaded.dataframe.index),
                    column_count=len(loaded.columns),
                    columns=loaded.columns,
                    created_at=datetime.now(UTC),
                    selected_sheet=loaded.selected_sheet,
                    storage_path=path,
                )
                self._write_metadata(dataset)
                self._registry.register(dataset)
                registered = True
                return dataset
            except OSError as exc:
                logger.error("Dataset ingestion storage operation failed")
                raise IngestionError(
                    "storage_error", "Dataset storage is unavailable.", 500
                ) from exc
            finally:
                if created and not registered:
                    self._cleanup(dataset_id, extension)

    def _cleanup(self, dataset_id: UUID, extension: str) -> None:
        try:
            path = self._path(dataset_id, extension)
            self._metadata_path(dataset_id, temporary=True).unlink(missing_ok=True)
            self._metadata_path(dataset_id).unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            path.parent.rmdir()
        except (OSError, IngestionError):
            # Do not mask the primary failure, or log filenames, contents, or paths.
            logger.error("Failed to remove an incomplete dataset upload")

    def get(self, dataset_id: UUID) -> StoredDataset:
        return self._registry.get(dataset_id)

    def list(self) -> list[StoredDataset]:
        return self._registry.list()

    @contextmanager
    def artifact_scope(self, dataset_id: UUID) -> Iterator[tuple[StoredDataset, Path]]:
        """Serialize derivative publication with original reload and deletion.

        Only these two fixed derivative names are owned by this service. Callers
        must never derive a storage path from a supplied filename or execution ID.
        """
        with self._lock:
            dataset = self.get(dataset_id)
            directory = self._stored_path(dataset).parent
            for name in ("cleaned.zip", "cleaned.tmp"):
                candidate = directory / name
                if (
                    candidate.is_symlink()
                    or candidate.is_junction()
                    or candidate.resolve() != candidate
                ):
                    raise IngestionError("storage_error", "Unsafe dataset storage location.", 500)
            yield dataset, directory

    def load_dataframe(self, dataset_id: UUID) -> pd.DataFrame:
        with self._lock:
            dataset = self.get(dataset_id)
            try:
                return load_dataset(self._stored_path(dataset), dataset.file_extension).dataframe
            except OSError as exc:
                logger.error("Dataset reload storage operation failed")
                raise IngestionError(
                    "storage_error", "Dataset storage is unavailable.", 500
                ) from exc

    def preview(self, dataset_id: UUID) -> DatasetPreview:
        dataset = self.get(dataset_id)
        frame = self.load_dataframe(dataset_id).head(PREVIEW_ROW_LIMIT)
        rows: list[tuple[PreviewValue, ...]] = []
        truncated_cell_count = 0
        for source_row in frame.itertuples(index=False, name=None):
            row: list[PreviewValue] = []
            for source_value in source_row:
                value, truncated = _preview_value(source_value)
                row.append(value)
                truncated_cell_count += int(truncated)
            rows.append(tuple(row))
        return DatasetPreview(
            dataset_id=dataset_id,
            columns=dataset.columns,
            rows=tuple(rows),
            displayed_row_count=len(rows),
            total_row_count=dataset.row_count,
            truncated_cell_count=truncated_cell_count,
        )

    def delete(self, dataset_id: UUID) -> None:
        with self._lock:
            dataset = self.get(dataset_id)
            try:
                path = self._stored_path(dataset)
                with self.artifact_scope(dataset_id) as (_, directory):
                    allowed = {
                        path.name,
                        METADATA_NAME,
                        METADATA_TEMP_NAME,
                        "cleaned.zip",
                        "cleaned.tmp",
                    }
                    if any(item.name not in allowed for item in directory.iterdir()):
                        raise OSError("Dataset directory contains unexpected files")
                    for name in ("cleaned.zip", "cleaned.tmp"):
                        (directory / name).unlink(missing_ok=True)
                self._metadata_path(dataset_id, temporary=True).unlink(missing_ok=True)
                self._metadata_path(dataset_id).unlink(missing_ok=True)
                path.unlink(missing_ok=True)
                # Never recursively delete: unexpected files must be left intact.
                if path.parent.exists():
                    path.parent.rmdir()
            except OSError as exc:
                logger.error("Dataset deletion storage operation failed")
                raise IngestionError("storage_error", "Dataset could not be deleted.", 500) from exc
            self._registry.delete(dataset_id)
