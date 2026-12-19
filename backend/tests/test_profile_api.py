"""Profile integration through ingestion, including strict JSON and original bytes."""

import hashlib
import json
from collections.abc import Iterator
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pandas.testing import assert_frame_equal

from backend.app.core.config import Settings
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.models import DatasetProfile
from backend.app.profiling.service import ProfilingService


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, profile_top_n=2))) as client:
        yield client


def excel_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["customer_id", "amount", "region", "constant", "created_at", "mixed", "notes"])
    sheet.append([1, 10, "North", "same", datetime(2025, 1, 1), 1, "private text"])
    sheet.append([2, 20, "South", "same", datetime(2025, 1, 2), "x", None])
    sheet.append([3, None, "North", "same", datetime(2025, 1, 3), None, None])
    sheet.append([4, 10000, "North", "same", datetime(2025, 1, 4), True, None])
    sheet.append([4, 10000, "North", "same", datetime(2025, 1, 4), True, None])
    data = BytesIO()
    workbook.save(data)
    workbook.close()
    return data.getvalue()


CSV = (
    b"customer_id,amount,region,constant,created_at,notes\n"
    b"001,10,North,same,2025-01-01,private text\n"
    b"002,,South,same,2025-01-02,\n"
    b"003,10000,North,same,2025-01-03,\n"
    b"003,10000,North,same,2025-01-03,\n"
)


def datasets(client: TestClient) -> DatasetService:
    return cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_profile_api_preserves_original_and_frame(client: TestClient, extension: str) -> None:
    raw = CSV if extension == "csv" else excel_bytes()
    upload = client.post("/datasets/upload", files={"file": ("sample." + extension, raw)})
    assert upload.status_code == 201
    dataset_id = UUID(upload.json()["dataset_id"])
    ingestion = datasets(client)
    metadata = ingestion.get(dataset_id)
    before_frame = ingestion.load_dataframe(dataset_id)
    before_bytes = metadata.storage_path.read_bytes()
    result = client.get(f"/datasets/{dataset_id}/profile")
    assert result.status_code == 200
    # Strict encoder independently rejects any NaN or Infinity in the response.
    json.dumps(result.json(), allow_nan=False)
    parsed = DatasetProfile.model_validate(result.json())
    assert parsed.row_count == metadata.row_count
    assert parsed.column_count == metadata.column_count
    assert parsed.original_filename == "sample." + extension
    assert parsed.options.top_n == 2
    assert parsed.duplicate_row_count == 1
    assert "constant" in parsed.constant_columns
    assert "storage_path" not in result.text
    assert "private text" not in result.text
    assert parsed.columns[-1].text_statistics is not None
    assert metadata.storage_path.read_bytes() == before_bytes == raw
    assert (
        hashlib.sha256(before_bytes).digest()
        == hashlib.sha256(metadata.storage_path.read_bytes()).digest()
    )
    assert_frame_equal(ingestion.load_dataframe(dataset_id), before_frame, check_exact=True)
    assert ingestion.get(dataset_id) == metadata
    assert client.get(f"/datasets/{dataset_id}/profile").json() == result.json()
    if extension == "csv":
        # Ingestion deliberately retains empty strings as values, not pandas nulls.
        assert parsed.missing_cell_count == 0
        assert parsed.columns[1].numeric_statistics is None
        assert parsed.columns[4].semantic_type == "datetime_candidate"
    else:
        assert parsed.missing_cell_count == 6
        amount = parsed.columns[1]
        assert amount.pandas_dtype == "object"
        assert amount.semantic_type == "numeric"
        assert amount.numeric_statistics is not None
        assert amount.numeric_statistics.mean == pytest.approx(5007.5)
        assert amount.numeric_statistics.max == 10000
        assert parsed.columns[4].semantic_type == "datetime"
        assert parsed.columns[5].semantic_type == "unknown"
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get(f"/datasets/{dataset_id}").status_code == 200
    assert len(client.get("/datasets").json()) == 1
    assert client.delete(f"/datasets/{dataset_id}").status_code == 204
    assert client.get(f"/datasets/{dataset_id}/profile").status_code == 404
    assert not metadata.storage_path.exists()


def test_profile_api_unknown_and_invalid_ids(client: TestClient) -> None:
    response = client.get(f"/datasets/{uuid4()}/profile")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "dataset_not_found"
    assert client.get("/datasets/not-a-uuid/profile").status_code == 422


def test_csv_identifier_and_numeric_like_evidence(client: TestClient) -> None:
    upload = client.post(
        "/datasets/upload",
        files={"file": ("data.csv", b"customer_id,salary\n001,100\n002,200\n003,300\n")},
    )
    result = client.get(f"/datasets/{upload.json()['dataset_id']}/profile").json()
    assert result["columns"][0]["semantic_type"] == "identifier"
    assert result["columns"][1]["semantic_type"] == "text"
    assert result["columns"][1]["numeric_like"] is True
    assert result["columns"][1]["numeric_statistics"] is None


def test_profile_service_reuses_ingestion_loader(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingestion = datasets(client)
    metadata = ingestion.ingest(BytesIO(b"a\n1\n"), "data.csv")
    expected = ingestion.load_dataframe(metadata.dataset_id)
    before = expected.copy(deep=True)
    loader = ingestion.load_dataframe
    calls: list[UUID] = []

    def tracked_loader(dataset_id: UUID) -> pd.DataFrame:
        calls.append(dataset_id)
        assert_frame_equal(loader(dataset_id), expected)
        return expected

    monkeypatch.setattr(ingestion, "load_dataframe", tracked_loader)
    result = ProfilingService(ingestion).profile(metadata.dataset_id)
    assert calls == [metadata.dataset_id]
    assert result.row_count == 1
    assert_frame_equal(expected, before, check_exact=True)


def test_unsupported_nested_data_has_controlled_response(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingestion = datasets(client)
    metadata = ingestion.ingest(BytesIO(b"a\n1\n"), "data.csv")

    def nested_loader(dataset_id: UUID) -> pd.DataFrame:
        return pd.DataFrame({"nested": [["private value"]]})

    monkeypatch.setattr(ingestion, "load_dataframe", nested_loader)
    response = client.get(f"/datasets/{metadata.dataset_id}/profile")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unsupported_profile_data"
    assert "private value" not in response.text
    assert "Traceback" not in response.text


def test_missing_original_returns_safe_storage_error(client: TestClient) -> None:
    ingestion = datasets(client)
    metadata = ingestion.ingest(BytesIO(b"a\n1\n"), "data.csv")
    metadata.storage_path.unlink()
    response = client.get(f"/datasets/{metadata.dataset_id}/profile")
    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "storage_error"
    assert str(metadata.storage_path) not in response.text


def test_openapi_has_profile_schema(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/datasets/{dataset_id}/profile"]["get"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/DatasetProfile"
    )
