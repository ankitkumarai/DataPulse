"""Full read-only lifecycle, safe errors, and single-load integration."""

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

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import EDAReport
from backend.app.analysis.service import EDAService
from backend.app.cleaning.service import CleaningService
from backend.app.core.config import Settings
from backend.app.ingestion.service import DatasetService
from backend.app.visualization.errors import VisualizationError
from backend.app.visualization.models import VisualizationReport
from backend.app.visualization.service import VisualizationEngine, VisualizationService
from backend.tests.test_cleaning_api import request_plan, sample


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_full_visualization_lifecycle(
    client: TestClient, extension: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = sample(extension)
    upload = client.post("/datasets/upload", files={"file": (f"sample.{extension}", raw)})
    assert upload.status_code == 201
    uid = UUID(upload.json()["dataset_id"])
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    service = cast(VisualizationService, state.visualization_service)
    original = datasets.load_dataframe(uid)
    snapshot = original.copy(deep=True)
    metadata = datasets.get(uid)
    before_metadata = metadata.model_dump_json()
    reports = {
        suffix: client.get(f"/datasets/{uid}/{suffix}").json()
        for suffix in ("profile", "quality", "cleaning-plan", "eda")
    }
    plan = request_plan(extension)
    plan_snapshot = plan.model_dump_json()
    assert (
        client.post(f"/datasets/{uid}/clean", json=plan.model_dump(mode="json")).status_code == 200
    )
    cleaning = cast(CleaningService, state.cleaning_service)
    output = cleaning.clean(uid, plan)
    audit_snapshot = output.metadata.model_dump_json()
    cleaned_snapshot = output.cleaned_dataframe.copy(deep=True)
    eda = cast(EDAService, state.eda_service).analyze_cleaned(output)
    eda_snapshot = eda.model_dump_json()
    clean_report = service.generate_cleaned(output, eda=eda)
    assert clean_report.source == "cleaned" and clean_report.row_count == 3
    assert clean_report.charts
    assert clean_report == service.generate_cleaned(output)
    assert eda.model_dump_json() == eda_snapshot
    assert output.metadata.model_dump_json() == audit_snapshot
    assert plan.model_dump_json() == plan_snapshot
    assert_frame_equal(output.cleaned_dataframe, cleaned_snapshot, check_exact=True)

    def no_cleaning(*args: object, **kwargs: object) -> None:
        pytest.fail("Visualization GET must not clean data")

    monkeypatch.setattr(CleaningService, "clean", no_cleaning)
    response = client.get(f"/datasets/{uid}/visualizations")
    assert response.status_code == 200
    result = VisualizationReport.model_validate(response.json())
    assert result.charts and result.source == "original" and result.row_count == 4
    assert response.json() == client.get(f"/datasets/{uid}/visualizations").json()
    assert "storage_path" not in response.text and str(metadata.storage_path) not in response.text
    assert "cleaned_dataframe" not in response.text
    json.dumps(response.json(), allow_nan=False)
    assert datasets.get(uid).model_dump_json() == before_metadata
    assert metadata.storage_path.read_bytes() == raw
    assert_frame_equal(original, snapshot, check_exact=True)
    assert_frame_equal(datasets.load_dataframe(uid), snapshot, check_exact=True)
    for suffix, before in reports.items():
        assert client.get(f"/datasets/{uid}/{suffix}").json() == before


def test_single_load_and_eda_reuse(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    metadata = datasets.ingest(BytesIO(sample("csv")), "data.csv")
    original_load = datasets.load_dataframe
    original_analyze = EDAEngine.analyze
    calls = {"load": 0, "eda": 0}

    def load(uid: UUID) -> pd.DataFrame:
        calls["load"] += 1
        return original_load(uid)

    def analyze(self: EDAEngine, frame: pd.DataFrame, **kwargs: object) -> EDAReport:
        calls["eda"] += 1
        return original_analyze(self, frame)

    monkeypatch.setattr(datasets, "load_dataframe", load)
    monkeypatch.setattr(EDAEngine, "analyze", analyze)
    assert client.get(f"/datasets/{metadata.dataset_id}/visualizations").status_code == 200
    assert calls == {"load": 1, "eda": 1}
    frame = original_load(metadata.dataset_id)
    eda = original_analyze(EDAEngine(), frame, dataset_id=metadata.dataset_id)
    service = cast(VisualizationService, state.visualization_service)
    service.generate_frame(frame, dataset_id=metadata.dataset_id, eda=eda)
    assert calls == {"load": 1, "eda": 1}
    with pytest.raises(VisualizationError):
        service.generate_frame(frame, dataset_id=uuid4(), eda=eda)
    cleaned = cast(CleaningService, state.cleaning_service).clean(
        metadata.dataset_id, request_plan("csv")
    )
    with pytest.raises(VisualizationError):
        service.generate_cleaned(cleaned, eda=eda)


def test_missing_empty_unsuitable_and_safe_errors(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get(f"/datasets/{uuid4()}/visualizations").status_code == 404
    assert client.get("/datasets/invalid/visualizations").status_code == 422
    datasets = cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)
    metadata = datasets.ingest(BytesIO(b"notes\nprivate prose\n"), "a.csv")
    response = client.get(f"/datasets/{metadata.dataset_id}/visualizations")
    assert response.status_code == 200 and response.json()["charts"] == []
    assert "private prose" not in response.text
    monkeypatch.setattr(datasets, "load_dataframe", lambda uid: pd.DataFrame())
    assert client.get(f"/datasets/{metadata.dataset_id}/visualizations").json()["charts"] == []

    def fail(*args: object, **kwargs: object) -> None:
        raise VisualizationError("sensitive internal path must not appear")

    monkeypatch.setattr(VisualizationEngine, "generate", fail)
    response = client.get(f"/datasets/{metadata.dataset_id}/visualizations")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "visualization_error"
    assert "sensitive internal" not in response.text and "Traceback" not in response.text
    assert (
        "get"
        in client.get("/openapi.json").json()["paths"]["/datasets/{dataset_id}/visualizations"]
    )
