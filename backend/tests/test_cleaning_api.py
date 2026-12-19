"""Upload-to-clean integration and immutable storage/API boundaries."""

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

from backend.app.cleaning.models import CleaningPlan, CleaningResult
from backend.app.cleaning.service import CleaningService
from backend.app.core.config import Settings
from backend.app.ingestion.service import DatasetService


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


def sample(extension: str) -> bytes:
    if extension == "csv":
        return b"value,city\n10, North \n20,South\n,North\n,North\n"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    rows: list[tuple[str | int | None, str]] = [
        ("value", "city"),
        (10, " North "),
        (20, "South"),
        (None, "North"),
        (None, "North"),
    ]
    for row in rows:
        sheet.append(row)
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()
    return stream.getvalue()


def request_plan(extension: str) -> CleaningPlan:
    specs = []
    if extension == "csv":
        specs.extend(
            [
                {"operation_type": "standardize_missing_values", "column_name": "value"},
                {"operation_type": "convert_numeric_like", "column_name": "value"},
            ]
        )
    specs.extend(
        [
            {"operation_type": "impute_numeric", "column_name": "value"},
            {"operation_type": "normalize_whitespace", "column_name": "city"},
            {"operation_type": "remove_duplicates"},
        ]
    )
    return CleaningPlan.model_validate(
        {
            "operations": [
                {**spec, "operation_id": f"step-{i}", "reason": "Explicit integration request"}
                for i, spec in enumerate(specs)
            ]
        }
    )


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_cleaning_lifecycle_preserves_every_original(client: TestClient, extension: str) -> None:
    raw = sample(extension)
    upload = client.post("/datasets/upload", files={"file": (f"sample.{extension}", raw)})
    assert upload.status_code == 201
    dataset_id = UUID(upload.json()["dataset_id"])
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    service = cast(CleaningService, state.cleaning_service)
    original = datasets.load_dataframe(dataset_id)
    snapshot = original.copy(deep=True)
    stored = datasets.get(dataset_id)
    metadata = stored.model_dump_json()
    profile = client.get(f"/datasets/{dataset_id}/profile").json()
    quality = client.get(f"/datasets/{dataset_id}/quality").json()
    plan = request_plan(extension)
    response = client.post(f"/datasets/{dataset_id}/clean", json=plan.model_dump(mode="json"))
    assert response.status_code == 200
    result = CleaningResult.model_validate(response.json())
    assert result.cleaned_row_count == 3
    assert result.operations_applied == len(plan.operations)
    assert result.validation_result.passed and not result.persisted
    assert [item.operation_id for item in result.audit_log] == [
        spec.operation_id for spec in plan.operations
    ]
    internal = service.clean(dataset_id, plan)
    assert internal.metadata == result
    assert internal.cleaned_dataframe is not original
    assert internal.cleaned_dataframe["value"].tolist() == [10, 20, 15]
    assert internal.cleaned_dataframe["city"].tolist() == ["North", "South", "North"]
    assert_frame_equal(original, snapshot, check_exact=True)
    assert_frame_equal(datasets.load_dataframe(dataset_id), snapshot, check_exact=True)
    assert stored.storage_path.read_bytes() == raw
    assert datasets.get(dataset_id).model_dump_json() == metadata
    assert client.get(f"/datasets/{dataset_id}/profile").json() == profile
    assert client.get(f"/datasets/{dataset_id}/quality").json() == quality
    assert (
        client.post(f"/datasets/{dataset_id}/clean", json=plan.model_dump(mode="json")).json()
        == response.json()
    )
    assert "storage_path" not in response.text
    assert str(stored.storage_path) not in response.text
    assert "North" not in response.text
    assert "cleaned_dataframe" not in response.text
    json.dumps(response.json(), allow_nan=False)


def test_cleaning_loads_once(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    datasets = cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)
    metadata = datasets.ingest(BytesIO(sample("csv")), "data.csv")
    original = datasets.load_dataframe(metadata.dataset_id)
    count = 0

    def load(dataset_id: UUID) -> pd.DataFrame:
        nonlocal count
        assert dataset_id == metadata.dataset_id
        count += 1
        return original

    monkeypatch.setattr(datasets, "load_dataframe", load)
    snapshot = original.copy(deep=True)
    response = client.post(
        f"/datasets/{metadata.dataset_id}/clean", json=request_plan("csv").model_dump(mode="json")
    )
    assert response.status_code == 200 and count == 1
    assert_frame_equal(original, snapshot, check_exact=True)


def test_cleaning_invalid_dataset(client: TestClient) -> None:
    assert client.post(f"/datasets/{uuid4()}/clean", json={}).status_code == 404
    assert client.post("/datasets/invalid/clean", json={}).status_code == 422


@pytest.mark.parametrize(
    "spec",
    [
        {"operation_type": "automatic_clean"},
        {"operation_type": "remove_duplicates", "parameters": {"keep": False}},
        {
            "operation_type": "impute_numeric",
            "column_name": "value",
            "parameters": {"strategy": "guess"},
        },
        {"operation_type": "normalize_whitespace", "column_name": "absent"},
    ],
)
def test_invalid_requests_are_safe(client: TestClient, spec: dict[str, object]) -> None:
    upload = client.post("/datasets/upload", files={"file": ("data.csv", sample("csv"))})
    dataset_id = upload.json()["dataset_id"]
    response = client.post(
        f"/datasets/{dataset_id}/clean",
        json={"operations": [{**spec, "operation_id": "invalid", "reason": "Explicit request"}]},
    )
    assert response.status_code == 422
    assert "Traceback" not in response.text and "storage_path" not in response.text


def test_failed_plan_returns_audit_prefix_only(client: TestClient) -> None:
    raw = b"value\n 10 \nprivate-invalid-value\n"
    upload = client.post("/datasets/upload", files={"file": ("data.csv", raw)})
    dataset_id = upload.json()["dataset_id"]
    response = client.post(
        f"/datasets/{dataset_id}/clean",
        json={
            "operations": [
                {
                    "operation_id": "trim",
                    "operation_type": "normalize_whitespace",
                    "column_name": "value",
                    "reason": "Trim",
                },
                {
                    "operation_id": "convert",
                    "operation_type": "convert_numeric_like",
                    "column_name": "value",
                    "reason": "Convert",
                },
            ]
        },
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["operation_id"] == "convert"
    assert not detail["result_committed"]
    assert [item["operation_id"] for item in detail["completed_audit"]] == ["trim"]
    assert "private-invalid-value" not in response.text
    datasets = cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)
    assert datasets.get(UUID(dataset_id)).storage_path.read_bytes() == raw


def test_empty_plan_and_openapi(client: TestClient) -> None:
    upload = client.post("/datasets/upload", files={"file": ("data.csv", sample("csv"))})
    response = client.post(f"/datasets/{upload.json()['dataset_id']}/clean", json={})
    assert response.status_code == 200
    assert response.json()["operations_applied"] == 0
    assert response.json()["original_row_count"] == response.json()["cleaned_row_count"]
    assert "post" in client.get("/openapi.json").json()["paths"]["/datasets/{dataset_id}/clean"]
