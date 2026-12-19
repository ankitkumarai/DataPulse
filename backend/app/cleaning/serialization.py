"""Bounded portable exports; strings in Excel are always literal, never formulas."""

import csv
import math
from collections.abc import Buffer
from datetime import date, datetime, time
from io import BytesIO, StringIO
from itertools import chain

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell

from backend.app.ingestion.errors import IngestionError

CSV_WARNING = (
    "CSV preserves original text, including formula-like values. Spreadsheet apps may execute "
    "these as formulas. Use the Excel download, which stores all text as literal cells."
)
PORTABILITY_WARNING = (
    "CSV has no cell types; missing values use empty fields. Excel preserves text, numbers and "
    "booleans; dates and numbers beyond Excel precision use lossless text. "
    "Excel represents empty strings as blank cells."
)


class BoundedBuffer(BytesIO):
    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    def write(self, data: Buffer, /) -> int:
        if self.tell() + memoryview(data).nbytes > self.limit:
            raise IngestionError(
                "cleaned_size_limit", "Cleaned output exceeds the size limit.", 413
            )
        return super().write(data)


def portable(value: object) -> str | bool | int | float | None:
    if (
        value is None
        or value is pd.NA
        or value is pd.NaT
        or (isinstance(value, float) and math.isnan(value))
    ):
        return None
    if isinstance(value, (datetime, date, time, pd.Timestamp)):
        return value.isoformat()
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value) if abs(value) >= 10**15 else value
    if isinstance(value, float):
        return (
            value if math.isfinite(value) and float(format(value, ".16g")) == value else str(value)
        )
    if isinstance(value, str):
        return value
    # pandas/numpy scalars expose item(); normalize before any serialization.
    item = getattr(value, "item", None)
    if callable(item):
        return portable(item())
    raise IngestionError("cleaned_serialization", "A cleaned value cannot be exported safely.", 422)


def serialize(frame: pd.DataFrame, limit: int) -> tuple[bytes, bytes, tuple[str, ...]]:
    csv_output = BoundedBuffer(limit)
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Cleaned data"
    sheet.freeze_panes = "A2"
    # Normal cells avoid openpyxl write-only temporary files and permit reliable
    # cleanup on failures. The caller bounds cells and aggregate text beforehand.
    text_budget = 0
    formula_like = False
    try:
        for index, row in enumerate(
            chain((tuple(frame.columns),), frame.itertuples(index=False, name=None)), start=1
        ):
            values = [portable(value) for value in row]
            for column, value in enumerate(values, start=1):
                if isinstance(value, str):
                    text_budget += len(value.encode("utf-8"))
                    if len(value) > 32767 or ILLEGAL_CHARACTERS_RE.search(value):
                        raise IngestionError(
                            "cleaned_serialization",
                            "Text cannot be represented losslessly in Excel.",
                            422,
                        )
                    formula_like |= value.lstrip().startswith(("=", "+", "-", "@"))
                if text_budget > limit:
                    raise IngestionError(
                        "cleaned_size_limit", "Cleaned text exceeds the size limit.", 413
                    )
                cell: Cell = sheet.cell(index, column, value)
                if isinstance(value, str):
                    cell.data_type = "s"
            record = StringIO(newline="")
            csv.writer(record, lineterminator="\n").writerow(values)
            csv_output.write(record.getvalue().encode("utf-8"))
        excel_output = BoundedBuffer(limit)
        workbook.save(excel_output)
        return (
            csv_output.getvalue(),
            excel_output.getvalue(),
            (PORTABILITY_WARNING, CSV_WARNING) if formula_like else (PORTABILITY_WARNING,),
        )
    finally:
        workbook.close()
