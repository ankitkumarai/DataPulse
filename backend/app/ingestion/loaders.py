"""Loss-minimizing CSV and openpyxl loaders producing pandas DataFrames."""

import csv
from dataclasses import dataclass
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.validators import validate_columns, validate_row_count


@dataclass(frozen=True)
class LoadedDataset:
    dataframe: pd.DataFrame
    columns: tuple[str, ...]
    selected_sheet: str | None = None


def load_csv(path: Path) -> LoadedDataset:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(source, strict=True)
            header = next(reader, None)
            if header is None:
                raise IngestionError("empty_dataset", "The CSV file is empty.")
            columns = validate_columns(list(header))
            rows: list[list[str]] = []
            for row in reader:
                # A blank physical record is retained as an all-empty data row.
                if not row:
                    row = [""] * len(columns)
                if len(row) != len(columns):
                    raise IngestionError(
                        "malformed_csv", "Each CSV record must have the same width as the header."
                    )
                rows.append(row)
    except UnicodeDecodeError as exc:
        raise IngestionError("invalid_encoding", "CSV files must use UTF-8 encoding.") from exc
    except csv.Error as exc:
        raise IngestionError("malformed_csv", "The CSV file could not be parsed.") from exc
    validate_row_count(len(rows))
    return LoadedDataset(pd.DataFrame(rows, columns=list(columns), dtype=object), columns)


def load_excel(path: Path) -> LoadedDataset:
    # Own the file handle even if openpyxl fails before returning a workbook.
    with path.open("rb") as source:
        try:
            # Inspect raw headers before pandas can rename them. Keep formulas.
            workbook = load_workbook(source, read_only=True, data_only=False, keep_links=False)
            try:
                for sheet in workbook.worksheets:
                    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
                    if not any(value is not None for row in rows for value in row):
                        continue
                    columns = validate_columns(rows[0])
                    validate_row_count(len(rows) - 1)
                    return LoadedDataset(
                        pd.DataFrame(rows[1:], columns=list(columns), dtype=object),
                        columns,
                        sheet.title,
                    )
            finally:
                workbook.close()
        except (
            BadZipFile,
            InvalidFileException,
            ParseError,
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            EOFError,
            OSError,
        ) as exc:
            raise IngestionError(
                "malformed_excel", "The XLSX workbook could not be parsed."
            ) from exc
    raise IngestionError("empty_dataset", "The workbook has no non-empty worksheet.")


def load_dataset(path: Path, extension: str) -> LoadedDataset:
    if extension == ".csv":
        return load_csv(path)
    if extension == ".xlsx":
        return load_excel(path)
    raise IngestionError("unsupported_extension", "Unsupported stored dataset format.", 415)
