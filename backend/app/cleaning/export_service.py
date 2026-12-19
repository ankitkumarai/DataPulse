"""Server-approved cleaning, bounded serialization and atomic derivative publication."""

import hashlib
import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from pydantic import ValidationError

from backend.app.cleaning.export_models import (
    CleanedArtifact,
    CleanedFormat,
    CleaningExecutionResult,
)
from backend.app.cleaning.serialization import serialize
from backend.app.cleaning.service import CleaningService
from backend.app.cleaning.validators import validate_input
from backend.app.core.config import Settings
from backend.app.decision.models import CleaningPlan
from backend.app.decision.service import CleaningDecisionService
from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.service import DatasetService

MANIFEST_LIMIT = 2 * 1024 * 1024
SERIALIZER_VERSION = "cleaned-v1"
MIMES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CleanedExportService:
    def __init__(
        self,
        datasets: DatasetService,
        decisions: CleaningDecisionService,
        cleaning: CleaningService,
        settings: Settings,
    ) -> None:
        self.datasets = datasets
        self.decisions = decisions
        self.cleaning = cleaning
        self.limits = (
            settings.cleaned_max_rows,
            settings.cleaned_max_columns,
            settings.cleaned_max_cells,
            settings.cleaned_max_file_size_mb * 1024 * 1024,
        )
        self.source_limit = settings.max_upload_size_mb * 1024 * 1024
        # Includes planning and downloads: no unbounded work queued behind the dataset lock.
        self._slot = BoundedSemaphore(1)

    @contextmanager
    def _scope(self, dataset_id: UUID) -> Iterator[Path]:
        if not self._slot.acquire(blocking=False):
            raise IngestionError(
                "cleaned_busy", "Another cleaned export is in progress. Retry shortly.", 429
            )
        try:
            with self.datasets.artifact_scope(dataset_id) as (_, directory):
                yield directory
        except OSError as exc:
            raise IngestionError(
                "cleaned_storage", "Cleaned dataset storage is unavailable.", 500
            ) from exc
        finally:
            self._slot.release()

    def _current(self, dataset_id: UUID) -> tuple[CleaningPlan, CleaningExecutionResult]:
        stored = self.datasets.get(dataset_id)
        rows, columns, cells, _ = self.limits
        if (
            stored.row_count > rows
            or stored.column_count > columns
            or stored.row_count * stored.column_count > cells
        ):
            raise IngestionError(
                "cleaned_size_limit", "This dataset exceeds cleaning export limits.", 413
            )
        # artifact_scope validated this original path; cap hashing even if externally altered.
        with stored.storage_path.open("rb") as source:
            content = source.read(self.source_limit + 1)
        if len(content) > self.source_limit:
            raise IngestionError("cleaned_size_limit", "The source exceeds the upload limit.", 413)
        source_hash = digest(content)
        plan = self.decisions.plan(dataset_id)
        identity = json.dumps(
            {
                "source": source_hash,
                "plan": plan.model_dump(mode="json"),
                "limits": self.limits,
                "serializer": SERIALIZER_VERSION,
                "engine": "phase4-v1",
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode()
        plan_hash = digest(identity)
        return plan, CleaningExecutionResult(
            dataset_id=dataset_id,
            execution_id=UUID(plan_hash[:32]),
            status="not_executed",
            plan_version=plan.plan_version,
            plan_hash=plan_hash,
            source_hash=source_hash,
            actions_proposed=len(plan.actions),
            review_actions=len(plan.review_items),
            abstained_actions=len(plan.abstentions),
            actions_skipped=len(plan.review_items) + len(plan.abstentions),
        )

    def _read(self, path: Path) -> tuple[CleaningExecutionResult, dict[str, bytes]] | None:
        if not path.exists():
            return None
        try:
            if path.stat().st_size > 2 * self.limits[3] + MANIFEST_LIMIT + 4096:
                raise ValueError("Bundle limit")
            with ZipFile(path) as bundle:
                entries = bundle.infolist()
                names = [entry.filename for entry in entries]
                if set(names) not in (
                    {"manifest.json"},
                    {"manifest.json", "cleaned.csv", "cleaned.xlsx"},
                ) or len(set(names)) != len(names):
                    raise ValueError("Bundle entries")
                for entry in entries:
                    limit = MANIFEST_LIMIT if entry.filename == "manifest.json" else self.limits[3]
                    if entry.compress_type != ZIP_STORED or entry.file_size > limit:
                        raise ValueError("Bundle size")
                record = CleaningExecutionResult.model_validate_json(bundle.read("manifest.json"))
                if record.execution_id != UUID(record.plan_hash[:32]):
                    raise ValueError("Execution identity")
                files = {name: bundle.read(name) for name in names if name != "manifest.json"}
                if record.status == "completed":
                    if (
                        record.result is None
                        or not record.result.persisted
                        or not record.result.validation_result.passed
                        or record.result.dataset_id != record.dataset_id
                    ):
                        raise ValueError("Incomplete validation")
                    if {a.format for a in record.artifacts} != {"csv", "xlsx"} or len(
                        record.artifacts
                    ) != 2:
                        raise ValueError("Missing artifacts")
                    for artifact in record.artifacts:
                        if not re.fullmatch(
                            r"[A-Za-z0-9_-]{1,68}\." + artifact.format, artifact.filename
                        ):
                            raise ValueError("Unsafe artifact name")
                        data = files[f"cleaned.{artifact.format}"]
                        if len(data) != artifact.size_bytes or digest(data) != artifact.sha256:
                            raise ValueError("Artifact integrity")
                elif record.status != "failed" or files or record.artifacts:
                    raise ValueError("Invalid saved status")
                return record, files
        except (BadZipFile, ValueError, KeyError, ValidationError) as exc:
            raise IngestionError(
                "cleaned_artifact_missing",
                "The cleaned artifact is unavailable. Clean the dataset again.",
                409,
            ) from exc

    def _publish(
        self, directory: Path, record: CleaningExecutionResult, files: dict[str, bytes]
    ) -> None:
        manifest = record.model_dump_json().encode()
        if len(manifest) > MANIFEST_LIMIT:
            raise IngestionError(
                "cleaned_size_limit", "The cleaning audit exceeds the export limit.", 413
            )
        temporary = directory / "cleaned.tmp"
        try:
            with temporary.open("wb") as stream:
                with ZipFile(stream, "w", compression=ZIP_STORED) as bundle:
                    bundle.writestr("manifest.json", manifest)
                    for name, data in files.items():
                        bundle.writestr(name, data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, directory / "cleaned.zip")
        finally:
            temporary.unlink(missing_ok=True)

    def status(self, dataset_id: UUID) -> CleaningExecutionResult:
        with self._scope(dataset_id) as directory:
            _, current = self._current(dataset_id)
            try:
                saved = self._read(directory / "cleaned.zip")
            except IngestionError:
                return current.model_copy(
                    update={
                        "status": "failed",
                        "error_code": "cleaned_artifact_missing",
                        "warnings": (
                            "The saved artifact is unavailable. Clean again to regenerate it.",
                        ),
                    }
                )
            if saved is None:
                return current
            if saved[0].dataset_id != dataset_id or saved[0].plan_hash != current.plan_hash:
                return current.model_copy(
                    update={
                        "status": "stale",
                        "warnings": (
                            "The saved result is stale. Clean again using the current plan.",
                        ),
                    }
                )
            return saved[0]

    def execute(self, dataset_id: UUID, expected_plan_hash: str) -> CleaningExecutionResult:
        with self._scope(dataset_id) as directory:
            plan, current = self._current(dataset_id)
            if expected_plan_hash != current.plan_hash:
                raise IngestionError(
                    "cleaned_stale_plan", "The cleaning plan changed. Refresh before cleaning.", 409
                )
            path = directory / "cleaned.zip"
            try:
                saved = self._read(path)
            except IngestionError:
                saved = None  # A corrupt/missing artifact can be safely regenerated.
            if (
                saved is not None
                and saved[0].dataset_id == dataset_id
                and saved[0].plan_hash == current.plan_hash
                and saved[0].status == "completed"
            ):
                return saved[0]
            path.unlink(missing_ok=True)
            try:
                output = self.cleaning.clean(dataset_id, plan.to_execution_plan())
                result, frame = output.metadata, output.cleaned_dataframe
                original = self.datasets.get(dataset_id)
                validate_input(frame)
                expected_columns = [
                    name for name in original.columns if name not in result.columns_removed
                ]
                if (
                    not result.validation_result.passed
                    or not all(a.validation.passed for a in result.audit_log)
                    or list(frame.columns) != expected_columns
                    or frame.shape != (result.cleaned_row_count, result.cleaned_column_count)
                    or result.original_row_count != original.row_count
                    or result.original_column_count != original.column_count
                    or tuple(a.operation_id for a in result.audit_log)
                    != tuple(a.action_id for a in plan.actions)
                    or result.operations_applied != len(plan.actions)
                ):
                    raise IngestionError(
                        "cleaned_validation", "Cleaned dataset validation failed.", 422
                    )
                csv_data, xlsx_data, warnings = serialize(frame, self.limits[3])
                stem = (
                    re.sub(r"[^A-Za-z0-9_-]", "_", Path(original.original_filename).stem)[
                        :60
                    ].strip("_")
                    or "dataset"
                )
                files = {"cleaned.csv": csv_data, "cleaned.xlsx": xlsx_data}
                formats: tuple[CleanedFormat, ...] = ("csv", "xlsx")
                artifacts = tuple(
                    CleanedArtifact(
                        format=fmt,
                        filename=f"{stem}_cleaned.{fmt}",
                        size_bytes=len(data),
                        sha256=digest(data),
                    )
                    for fmt, data in zip(formats, (csv_data, xlsx_data), strict=True)
                )
                completed = current.model_copy(
                    update={
                        "status": "completed",
                        "created_at": datetime.now(UTC),
                        "result": result.model_copy(update={"persisted": True}),
                        "artifacts": artifacts,
                        "warnings": warnings
                        + result.validation_result.warnings
                        + (
                            ("No automatic cleaning changes were required.",)
                            if not plan.actions
                            else ()
                        ),
                    }
                )
                self._publish(directory, completed, files)
                return completed
            except Exception as exc:
                code = exc.code if isinstance(exc, IngestionError) else "cleaned_failed"
                failed = current.model_copy(
                    update={"status": "failed", "error_code": code, "created_at": datetime.now(UTC)}
                )
                self._publish(directory, failed, {})
                if isinstance(exc, IngestionError):
                    raise
                raise IngestionError(
                    "cleaned_failed",
                    "Cleaning or export failed. The original dataset is unchanged.",
                    422,
                ) from exc

    def download(
        self, dataset_id: UUID, execution_id: UUID, fmt: CleanedFormat
    ) -> tuple[bytes, str]:
        with self._scope(dataset_id) as directory:
            _, current = self._current(dataset_id)
            saved = self._read(directory / "cleaned.zip")
            if saved is None or saved[0].status != "completed":
                raise IngestionError(
                    "cleaned_artifact_missing", "Clean the dataset before downloading.", 404
                )
            record, files = saved
            if (
                record.dataset_id != dataset_id
                or record.plan_hash != current.plan_hash
                or record.execution_id != execution_id
            ):
                raise IngestionError(
                    "cleaned_stale_plan",
                    "This cleaned download is stale. Refresh and clean again.",
                    409,
                )
            artifact = next(a for a in record.artifacts if a.format == fmt)
            # Do not trust even locally persisted disposition text.
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,68}\.(csv|xlsx)", artifact.filename):
                raise IngestionError(
                    "cleaned_artifact_missing", "The cleaned filename is invalid. Clean again.", 409
                )
            return files[f"cleaned.{fmt}"], artifact.filename
