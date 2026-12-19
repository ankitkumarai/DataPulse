"""Read-only HTTP planning lifecycle and one-load service composition."""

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

from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.core.config import Settings
from backend.app.decision.models import CleaningPlan, Decision
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.models import DatasetProfile
from backend.app.profiling.service import ProfilingService
from backend.app.quality.models import DatasetQualityReport
from backend.app.quality.service import QualityService


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


def sample(extension: str) -> bytes:
    if extension == "csv":
        return b"customer_id,amount,city\n001,10, North \n002,20,North\n003,,north\n003,,north\n"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["customer_id", "amount", "city", "empty", "constant"])
    for i in range(100):
        sheet.append([i, float(i) if i else None, " North " if i % 2 else "South", None, "fixed"])
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_read_only_planning_lifecycle(
    client: TestClient, extension: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = sample(extension)
    upload = client.post("/datasets/upload", files={"file": (f"sample.{extension}", raw)})
    assert upload.status_code == 201
    uid = UUID(upload.json()["dataset_id"])
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    original = datasets.load_dataframe(uid)
    snapshot = original.copy(deep=True)
    metadata = datasets.get(uid)
    before_metadata = metadata.model_dump_json()
    profile = client.get(f"/datasets/{uid}/profile").json()
    quality = client.get(f"/datasets/{uid}/quality").json()

    def no_execution(*args: object, **kwargs: object) -> None:
        pytest.fail("Planning must never call the cleaning executor")

    monkeypatch.setattr(CleaningPipeline, "run", no_execution)
    response = client.get(f"/datasets/{uid}/cleaning-plan")
    assert response.status_code == 200
    plan = CleaningPlan.model_validate(response.json())
    assert plan.dataset_id == uid and plan.plan_version == "1.0"
    assert plan.actions and plan.review_items and plan.abstentions
    assert all(item.column_name != "customer_id" for item in (*plan.actions, *plan.review_items))
    assert any(
        item.column_name == "customer_id" and item.decision == Decision.ABSTAIN
        for item in plan.abstentions
    )
    assert response.json() == client.get(f"/datasets/{uid}/cleaning-plan").json()
    assert "North" not in response.text and "storage_path" not in response.text
    assert str(metadata.storage_path) not in response.text
    json.dumps(response.json(), allow_nan=False)
    assert metadata.storage_path.read_bytes() == raw
    assert datasets.get(uid).model_dump_json() == before_metadata
    assert_frame_equal(original, snapshot, check_exact=True)
    assert_frame_equal(datasets.load_dataframe(uid), snapshot, check_exact=True)
    assert client.get(f"/datasets/{uid}/profile").json() == profile
    assert client.get(f"/datasets/{uid}/quality").json() == quality
    assert client.get("/datasets").json() == [upload.json()]


def test_service_loads_profiles_and_assesses_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    profiling = cast(ProfilingService, state.profiling_service)
    quality = cast(QualityService, state.quality_service)
    metadata = datasets.ingest(BytesIO(sample("csv")), "sample.csv")
    original = datasets.load_dataframe(metadata.dataset_id)
    snapshot = original.copy(deep=True)
    calls = {"load": 0, "profile": 0, "quality": 0}
    original_profile = profiling.profile
    original_assess = quality.assess_profile

    def load(uid: UUID) -> pd.DataFrame:
        assert uid == metadata.dataset_id
        calls["load"] += 1
        return original

    def profile(uid: UUID) -> DatasetProfile:
        calls["profile"] += 1
        return original_profile(uid)

    def assess(detected: DatasetProfile) -> DatasetQualityReport:
        calls["quality"] += 1
        return original_assess(detected)

    monkeypatch.setattr(datasets, "load_dataframe", load)
    monkeypatch.setattr(profiling, "profile", profile)
    monkeypatch.setattr(quality, "assess_profile", assess)
    response = client.get(f"/datasets/{metadata.dataset_id}/cleaning-plan")
    assert response.status_code == 200
    assert calls == {"load": 1, "profile": 1, "quality": 1}
    assert_frame_equal(original, snapshot, check_exact=True)


def test_missing_invalid_deleted_dataset(client: TestClient) -> None:
    assert client.get(f"/datasets/{uuid4()}/cleaning-plan").status_code == 404
    assert client.get("/datasets/not-a-uuid/cleaning-plan").status_code == 422
    upload = client.post("/datasets/upload", files={"file": ("sample.csv", sample("csv"))})
    uid = upload.json()["dataset_id"]
    assert client.delete(f"/datasets/{uid}").status_code == 204
    assert (
        client.get(f"/datasets/{uid}/cleaning-plan").json()["detail"]["code"] == "dataset_not_found"
    )


def test_no_issues_and_openapi(client: TestClient) -> None:
    # Two valid distinct categories: no missingness, duplicates, or formatting issues.
    upload = client.post(
        "/datasets/upload", files={"file": ("simple.csv", b"city\nNorth\nSouth\n")}
    )
    response = client.get(f"/datasets/{upload.json()['dataset_id']}/cleaning-plan")
    assert response.status_code == 200
    result = response.json()
    assert result["actions"] == result["review_items"] == result["abstentions"] == []
    schema = client.get("/openapi.json").json()
    assert "get" in schema["paths"]["/datasets/{dataset_id}/cleaning-plan"]
    assert "post" in schema["paths"]["/datasets/{dataset_id}/clean"]


def test_unsupported_profile_remains_safe(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    datasets = cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)
    metadata = datasets.ingest(BytesIO(sample("csv")), "sample.csv")
    monkeypatch.setattr(datasets, "load_dataframe", lambda uid: pd.DataFrame({"a": [[1]]}))
    response = client.get(f"/datasets/{metadata.dataset_id}/cleaning-plan")
    assert response.status_code == 422
    assert "Traceback" not in response.text and "storage_path" not in response.text
