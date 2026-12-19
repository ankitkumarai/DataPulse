"""Quality service/API regressions and full read-only boundary verification."""

import hashlib
import json
from collections.abc import Iterator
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
from backend.app.quality.models import DatasetQualityReport, Dimension
from backend.app.quality.service import QualityService


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


def datasets(client: TestClient) -> DatasetService:
    return cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)


def excel_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["id", "amount", "city", "optional", "notes"])
    cities = ["North", "north", " NORTH ", "South", "South", "North", "North"]
    for index, amount in enumerate([1, 2, 3, 4, 5, 6, 1000]):
        sheet.append([index + 1, amount, cities[index], None, "private notes"])
    sheet.append([1, 1, "North", None, "private notes"])
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_quality_lifecycle_and_read_only(client: TestClient, extension: str) -> None:
    raw = (
        b"id,city,amount,notes\n001,North,10,private notes\n002,north,20,private notes\n"
        b"003,South,,private notes\n003,South,,private notes\n"
        if extension == "csv"
        else excel_bytes()
    )
    upload = client.post("/datasets/upload", files={"file": ("data." + extension, raw)})
    assert upload.status_code == 201
    dataset_id = UUID(upload.json()["dataset_id"])
    ingestion = datasets(client)
    metadata = ingestion.get(dataset_id)
    before_metadata = metadata.model_dump_json()
    before_frame = ingestion.load_dataframe(dataset_id)
    before_profile = client.get(f"/datasets/{dataset_id}/profile").json()
    before_hash = hashlib.sha256(metadata.storage_path.read_bytes()).digest()
    response = client.get(f"/datasets/{dataset_id}/quality")
    assert response.status_code == 200
    report = DatasetQualityReport.model_validate(response.json())
    assert report.dataset_id == dataset_id
    assert len(report.dimensions) == 5
    assert report.overall_score is not None and 0 <= report.overall_score <= 100
    assert any(item.id == "duplicate_rows:dataset" for item in report.issues)
    assert any(item.id.startswith("potential_category_fragmentation:") for item in report.issues)
    assert report.recommendations
    assert "storage_path" not in response.text
    assert str(metadata.storage_path) not in response.text
    assert "private notes" not in response.text
    assert "North" not in response.text
    json.dumps(response.json(), allow_nan=False)
    assert client.get(f"/datasets/{dataset_id}/quality").json() == response.json()
    assert client.get(f"/datasets/{dataset_id}/profile").json() == before_profile
    assert ingestion.get(dataset_id).model_dump_json() == before_metadata
    assert_frame_equal(ingestion.load_dataframe(dataset_id), before_frame, check_exact=True)
    assert metadata.storage_path.read_bytes() == raw
    assert hashlib.sha256(metadata.storage_path.read_bytes()).digest() == before_hash
    if extension == "xlsx":
        assert any(item.id.startswith("all_null_column:") for item in report.issues)
        assert any(item.id.startswith("potential_statistical_outliers:") for item in report.issues)
    else:
        assert (
            next(
                item.score for item in report.dimensions if item.dimension == Dimension.COMPLETENESS
            )
            == 100
        )
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get(f"/datasets/{dataset_id}").json() == upload.json()
    assert client.get("/datasets").json() == [upload.json()]
    assert client.delete(f"/datasets/{dataset_id}").status_code == 204
    assert client.get(f"/datasets/{dataset_id}/quality").status_code == 404
    assert not metadata.storage_path.exists()


def test_quality_unknown_and_invalid_ids(client: TestClient) -> None:
    response = client.get(f"/datasets/{uuid4()}/quality")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "dataset_not_found"
    assert client.get("/datasets/not-a-uuid/quality").status_code == 422


def test_quality_service_calls_profiler_and_loader_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingestion = datasets(client)
    metadata = ingestion.ingest(BytesIO(b"a\n1\n2\n3\n4\n"), "a.csv")
    profiling = cast(ProfilingService, cast(FastAPI, client.app).state.profiling_service)
    frame = ingestion.load_dataframe(metadata.dataset_id)
    before = frame.copy(deep=True)
    original_profile = profiling.profile
    loader_calls: list[UUID] = []
    profile_calls: list[UUID] = []

    def tracked_loader(dataset_id: UUID) -> pd.DataFrame:
        loader_calls.append(dataset_id)
        return frame

    def tracked_profile(dataset_id: UUID) -> DatasetProfile:
        profile_calls.append(dataset_id)
        return original_profile(dataset_id)

    monkeypatch.setattr(ingestion, "load_dataframe", tracked_loader)
    monkeypatch.setattr(profiling, "profile", tracked_profile)
    QualityService(profiling).assess(metadata.dataset_id)
    assert loader_calls == profile_calls == [metadata.dataset_id]
    assert_frame_equal(frame, before, check_exact=True)


def test_quality_storage_error_uses_existing_convention(client: TestClient) -> None:
    metadata = datasets(client).ingest(BytesIO(b"a\n1\n"), "a.csv")
    metadata.storage_path.unlink()
    response = client.get(f"/datasets/{metadata.dataset_id}/quality")
    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "storage_error"
    assert str(metadata.storage_path) not in response.text


def test_quality_unsupported_profile_error_is_preserved(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingestion = datasets(client)
    metadata = ingestion.ingest(BytesIO(b"a\n1\n"), "a.csv")

    def unsupported(dataset_id: UUID) -> pd.DataFrame:
        return pd.DataFrame({"nested": [["private"]]})

    monkeypatch.setattr(ingestion, "load_dataframe", unsupported)
    response = client.get(f"/datasets/{metadata.dataset_id}/quality")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unsupported_profile_data"
    assert "private" not in response.text


def test_openapi_documents_quality_report(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/datasets/{dataset_id}/quality"]["get"]
    response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert response_schema["$ref"].endswith("/DatasetQualityReport")
