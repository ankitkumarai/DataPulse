"""Original HTTP fallback and explicit cleaned-frame integration, without mutation."""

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
from pandas.testing import assert_frame_equal

from backend.app.analysis.models import DataSource, EDAReport
from backend.app.analysis.service import EDAService
from backend.app.cleaning.service import CleaningService
from backend.app.core.config import Settings
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.profiler import DatasetProfiler
from backend.tests.test_cleaning_api import request_plan, sample


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_full_lifecycle_and_cleaned_frame(client: TestClient, extension: str) -> None:
    raw = sample(extension)
    upload = client.post("/datasets/upload", files={"file": (f"data.{extension}", raw)})
    assert upload.status_code == 201
    uid = UUID(upload.json()["dataset_id"])
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    cleaning = cast(CleaningService, state.cleaning_service)
    analysis = cast(EDAService, state.eda_service)
    metadata = datasets.get(uid)
    snapshot = datasets.load_dataframe(uid)
    before_metadata = metadata.model_dump_json()
    profile = client.get(f"/datasets/{uid}/profile").json()
    quality = client.get(f"/datasets/{uid}/quality").json()
    decisions = client.get(f"/datasets/{uid}/cleaning-plan")
    assert decisions.status_code == 200
    plan = request_plan(extension)
    cleaned_response = client.post(f"/datasets/{uid}/clean", json=plan.model_dump(mode="json"))
    assert cleaned_response.status_code == 200
    output = cleaning.clean(uid, plan)
    cleaned_snapshot = output.cleaned_dataframe.copy(deep=True)
    cleaned_eda = analysis.analyze_cleaned(output)
    assert cleaned_eda.source == DataSource.CLEANED and cleaned_eda.row_count == 3
    assert cleaned_eda.numeric_analysis[0].statistics.mean == 15
    assert cleaned_eda.missing_cell_count == 0
    assert cleaned_eda == analysis.analyze_cleaned(output)
    assert_frame_equal(output.cleaned_dataframe, cleaned_snapshot, check_exact=True)
    response = client.get(f"/datasets/{uid}/eda")
    assert response.status_code == 200
    report = EDAReport.model_validate(response.json())
    assert report.source == DataSource.ORIGINAL and report.row_count == 4
    assert report.dataset_id == uid
    assert response.json() == client.get(f"/datasets/{uid}/eda").json()
    assert "storage_path" not in response.text and str(metadata.storage_path) not in response.text
    assert "dataframe" not in response.text.lower()
    assert "raw_rows" not in response.text
    json.dumps(response.json(), allow_nan=False)
    assert metadata.storage_path.read_bytes() == raw
    assert datasets.get(uid).model_dump_json() == before_metadata
    assert_frame_equal(datasets.load_dataframe(uid), snapshot, check_exact=True)
    assert client.get(f"/datasets/{uid}/profile").json() == profile
    assert client.get(f"/datasets/{uid}/quality").json() == quality
    assert client.get(f"/datasets/{uid}/cleaning-plan").json() == decisions.json()


def test_one_load_one_profile_no_cleaning(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    metadata = datasets.ingest(BytesIO(sample("csv")), "data.csv")
    frame = datasets.load_dataframe(metadata.dataset_id)
    counts = {"load": 0, "profile": 0}
    original_profile = DatasetProfiler.profile

    def load(uid: UUID) -> pd.DataFrame:
        counts["load"] += 1
        return frame

    def profile(
        self: DatasetProfiler,
        dataframe: pd.DataFrame,
        *,
        dataset_id: UUID,
        original_filename: str | None = None,
    ) -> object:
        counts["profile"] += 1
        return original_profile(
            self, dataframe, dataset_id=dataset_id, original_filename=original_filename
        )

    def no_cleaning(*args: object, **kwargs: object) -> None:
        pytest.fail("EDA must never clean data")

    monkeypatch.setattr(datasets, "load_dataframe", load)
    monkeypatch.setattr(DatasetProfiler, "profile", profile)
    monkeypatch.setattr(CleaningService, "clean", no_cleaning)
    assert client.get(f"/datasets/{metadata.dataset_id}/eda").status_code == 200
    assert counts == {"load": 1, "profile": 1}
    service = cast(EDAService, state.eda_service)
    assert service.analyze_frame(frame).source == DataSource.SUPPLIED
    assert counts["load"] == 1


@pytest.mark.parametrize(
    "raw", [b"city\nNorth\nSouth\n", b"value\n1\n2\n3\n", b"notes\nprivate prose\nother text\n"]
)
def test_csv_content_and_privacy(client: TestClient, raw: bytes) -> None:
    upload = client.post("/datasets/upload", files={"file": ("sample.csv", raw)})
    response = client.get(f"/datasets/{upload.json()['dataset_id']}/eda")
    assert response.status_code == 200
    assert "private prose" not in response.text
    assert "other text" not in response.text


def test_ids_empty_and_unsupported_data(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get(f"/datasets/{uuid4()}/eda").status_code == 404
    assert client.get("/datasets/invalid/eda").status_code == 422
    datasets = cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)
    metadata = datasets.ingest(BytesIO(b"a\n1\n"), "a.csv")
    monkeypatch.setattr(
        datasets, "load_dataframe", lambda uid: pd.DataFrame({"a": pd.Series(dtype=float)})
    )
    response = client.get(f"/datasets/{metadata.dataset_id}/eda")
    assert response.status_code == 200 and response.json()["row_count"] == 0
    monkeypatch.setattr(datasets, "load_dataframe", lambda uid: pd.DataFrame({"a": [[1]]}))
    assert client.get(f"/datasets/{metadata.dataset_id}/eda").status_code == 422
    assert "get" in client.get("/openapi.json").json()["paths"]["/datasets/{dataset_id}/eda"]
