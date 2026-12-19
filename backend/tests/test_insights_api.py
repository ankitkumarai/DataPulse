"""Read-only HTTP lifecycle, one analytical pass, cleaned input and mock providers."""

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import cast
from unittest.mock import patch
from uuid import UUID, uuid4

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pandas.testing import assert_frame_equal

from backend.app.analysis.analysis import EDAEngine
from backend.app.cleaning.service import CleaningService
from backend.app.core.config import Settings
from backend.app.ingestion.service import DatasetService
from backend.app.insights.models import InsightOptions
from backend.app.insights.service import InsightService
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.visualization.service import VisualizationService
from backend.tests.test_cleaning_api import request_plan, sample
from backend.tests.test_insights import MockProvider


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_full_insight_lifecycle(client: TestClient, extension: str) -> None:
    raw = sample(extension)
    upload = client.post("/datasets/upload", files={"file": (f"sample.{extension}", raw)})
    assert upload.status_code == 201
    uid = UUID(upload.json()["dataset_id"])
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    original = datasets.load_dataframe(uid).copy(deep=True)
    metadata = datasets.get(uid)
    snapshots = {
        suffix: client.get(f"/datasets/{uid}/{suffix}").json()
        for suffix in ("profile", "quality", "cleaning-plan", "eda", "visualizations")
    }
    plan = request_plan(extension)
    plan_snapshot = plan.model_dump_json()
    assert (
        client.post(f"/datasets/{uid}/clean", json=plan.model_dump(mode="json")).status_code == 200
    )
    response = client.get(f"/datasets/{uid}/insights")
    assert response.status_code == 200
    report = response.json()
    assert report["source"] == "original"
    assert report["generated_insight_count"] > 0
    assert report["generated_insight_count"] <= 30
    assert report == client.get(f"/datasets/{uid}/insights").json()
    json.dumps(report, allow_nan=False)
    service = cast(InsightService, state.insight_service)
    cleaning = cast(CleaningService, state.cleaning_service)
    cleaned = cleaning.clean(uid, plan)
    cleaned_before = cleaned.cleaned_dataframe.copy(deep=True)
    audit = cleaned.metadata.model_dump_json()
    visualizations = cast(VisualizationService, state.visualization_service)
    charts = visualizations.generate_cleaned(cleaned)
    result = asyncio.run(service.generate_cleaned(cleaned, charts=charts))
    assert result.source == "cleaned"
    assert result.row_count == len(cleaned_before)
    assert_frame_equal(cleaned.cleaned_dataframe, cleaned_before)
    assert cleaned.metadata.model_dump_json() == audit
    assert plan.model_dump_json() == plan_snapshot
    assert metadata.storage_path.read_bytes() == raw
    assert_frame_equal(datasets.load_dataframe(uid), original)
    for suffix, snapshot in snapshots.items():
        assert client.get(f"/datasets/{uid}/{suffix}").json() == snapshot


@pytest.mark.parametrize("mode", ["success", "claim", "unavailable", "timeout"])
def test_mock_provider_api(client: TestClient, mode: str) -> None:
    state = cast(FastAPI, client.app).state
    provider = MockProvider(mode)
    state.insight_service = InsightService(
        state.dataset_service, InsightOptions(llm_enabled=True, llm_timeout_seconds=0.01), provider
    )
    uid = client.post("/datasets/upload", files={"file": ("a.csv", sample("csv"))}).json()[
        "dataset_id"
    ]
    response = client.get(f"/datasets/{uid}/insights")
    assert response.status_code == 200
    result = response.json()
    assert len(provider.calls) == 1
    assert any(i["llm_generated"] for i in result["insights"]) == (mode == "success")
    assert bool(result["warnings"]) == (mode != "success")


@pytest.mark.parametrize("raw", [b"value\n", b"notes\nprivate prose that must remain private\n"])
def test_empty_unsuitable_api(
    client: TestClient, raw: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    uploaded = client.post("/datasets/upload", files={"file": ("a.csv", b"value\n1\n")})
    assert uploaded.status_code == 201
    if raw == b"value\n":
        datasets = cast(FastAPI, client.app).state.dataset_service
        monkeypatch.setattr(datasets, "load_dataframe", lambda uid: pd.DataFrame())
    else:
        uploaded = client.post("/datasets/upload", files={"file": ("a.csv", raw)})
    response = client.get(f"/datasets/{uploaded.json()['dataset_id']}/insights")
    assert response.status_code == 200
    assert "private prose" not in response.text
    json.dumps(response.json(), allow_nan=False)


def test_unknown_dataset(client: TestClient) -> None:
    assert client.get(f"/datasets/{uuid4()}/insights").status_code == 404
    assert client.get("/datasets/not-a-uuid/insights").status_code == 422


def test_one_load_one_profile_one_eda_no_charts(client: TestClient) -> None:
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    uid = client.post("/datasets/upload", files={"file": ("a.csv", sample("csv"))}).json()[
        "dataset_id"
    ]
    with (
        patch.object(datasets, "load_dataframe", wraps=datasets.load_dataframe) as load,
        patch.object(
            DatasetProfiler, "profile", autospec=True, side_effect=DatasetProfiler.profile
        ) as profile,
        patch.object(
            EDAEngine,
            "analyze_with_profile",
            autospec=True,
            side_effect=EDAEngine.analyze_with_profile,
        ) as eda,
        patch.object(
            VisualizationService, "generate", side_effect=AssertionError("No regeneration")
        ),
    ):
        assert client.get(f"/datasets/{uid}/insights").status_code == 200
    assert load.call_count == profile.call_count == eda.call_count == 1


def test_env_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INSIGHTS_MAX_TOTAL", "2")
    monkeypatch.setenv("INSIGHTS_LLM_ENABLED", "true")
    monkeypatch.setenv("INSIGHTS_LLM_MODEL", "test-model")
    options = Settings().insight_options()
    assert options.max_total == 2
    assert options.llm_enabled
    assert options.llm_model == "test-model"
    monkeypatch.setenv("INSIGHTS_LLM_TIMEOUT_SECONDS", "nan")
    with pytest.raises(ValueError):
        Settings()
