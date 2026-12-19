"""Portable value fidelity, literal Excel cells and deterministic bounded CSV."""

import csv
from datetime import UTC, datetime
from io import BytesIO, StringIO

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from backend.app.cleaning.serialization import BoundedBuffer, portable, serialize
from backend.app.ingestion.errors import IngestionError


def test_portable_types_literal_headers_and_values() -> None:
    frame = pd.DataFrame(
        {
            "=header": ["=1+1", "+CMD", "@SUM(A1)", "-formula", "#N/A", "001", "café,\n東京", ""],
            "typed": [
                True,
                1.5,
                10**16,
                datetime(2024, 1, 2, tzinfo=UTC),
                None,
                float("inf"),
                float("-inf"),
                4,
            ],
        },
        dtype=object,
    )
    csv_bytes, xlsx, warnings = serialize(frame, 100000)
    assert csv_bytes == serialize(frame, 100000)[0]
    assert len(warnings) == 2
    rows = list(csv.reader(StringIO(csv_bytes.decode())))
    book = load_workbook(BytesIO(xlsx))
    assert book.active is not None
    assert book.active["A1"].data_type == "s"
    assert book.active["A6"].data_type == "s"  # #N/A is user text, not an Excel error.
    assert book.active["B2"].value is True
    assert book.active["B3"].value == 1.5
    assert book.active["B4"].value == str(10**16)
    assert book.active["B5"].value == "2024-01-02T00:00:00+00:00"
    assert book.active["A8"].value == "café,\n東京"
    assert book.active["B7"].value == "inf"
    assert rows[4][1] == "2024-01-02T00:00:00+00:00"
    assert rows[-1][0] == ""
    book.close()


@pytest.mark.parametrize(
    "value", ["x" * 32768, "illegal\x00text", "illegal\x01text"], ids=["long", "null", "control"]
)
def test_excel_unrepresentable_text_rejected_instead_of_truncated(value: str) -> None:
    with pytest.raises(IngestionError, match="losslessly"):
        serialize(pd.DataFrame({"text": [value]}), 100000)


@pytest.mark.parametrize("limit", [20, 150, 1000])
def test_output_caps_apply_during_writes(limit: int) -> None:
    with pytest.raises(IngestionError):
        serialize(pd.DataFrame({"text": ["x" * 100]}), limit)


def test_scalar_normalization_and_unsupported_objects() -> None:
    assert portable(np.int64(42)) == 42
    assert portable(1.2345678901234567) == "1.2345678901234567"
    assert portable(np.float64(float("nan"))) is None
    assert portable(pd.NA) is None
    assert portable(pd.NaT) is None
    with pytest.raises(IngestionError):
        portable(object())
    buffer = BoundedBuffer(4)
    buffer.write(memoryview(b"abcd"))
    with pytest.raises(IngestionError):
        buffer.write(b"e")
