"""Basic format and structural validation; no data cleaning."""

from collections.abc import Sequence
from pathlib import PurePosixPath

from backend.app.ingestion.errors import IngestionError


def validate_filename(filename: str | None, allowed_extensions: list[str]) -> tuple[str, str]:
    if not filename or not filename.strip() or "\x00" in filename:
        raise IngestionError("invalid_filename", "A non-empty filename is required.")
    # Only the suffix is used for storage; even traversal filenames remain metadata.
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if extension not in {".csv", ".xlsx"} or extension not in allowed_extensions:
        raise IngestionError(
            "unsupported_extension",
            "Unsupported file format. Allowed formats: "
            + ", ".join(allowed_extensions)
            + ". Legacy .xls files are not supported.",
            415,
        )
    return filename, extension


def validate_columns(values: Sequence[object]) -> tuple[str, ...]:
    if not values:
        raise IngestionError("invalid_columns", "The dataset must contain at least one column.")
    columns: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise IngestionError("invalid_columns", "Column names must be non-blank text.")
        if value in columns:
            raise IngestionError("invalid_columns", "Duplicate column names are not allowed.")
        columns.append(value)
    return tuple(columns)


def validate_row_count(row_count: int) -> None:
    if row_count == 0:
        raise IngestionError("empty_dataset", "The dataset must contain at least one data row.")
