"""CSV/XLSX lifecycle, lazy artifact reuse, safe failures and read-only snapshots."""

import asyncio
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
from backend.app.core.config import Settings
from backend.app.ingestion.service import DatasetService
from backend.app.insights.generator import InsightEngine
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.reports.composer import ReportComposer
from backend.app.reports.errors import ReportError
from backend.app.reports.models import Report
from backend.app.reports.serializer import content_json
from backend.app.reports.service import ReportService
from backend.app.visualization.service import VisualizationEngine
from backend.tests.test_cleaning_api import request_plan, sample
from backend.tests.test_insights import MockProvider


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        yield client


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_full_report_lifecycle(client: TestClient, extension: str) -> None:
    raw = sample(extension)
    uploaded = client.post("/datasets/upload", files={"file": (f"sample.{extension}", raw)})
    assert uploaded.status_code == 201
    uid = UUID(uploaded.json()["dataset_id"])
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    original = datasets.load_dataframe(uid).copy(deep=True)
    metadata = datasets.get(uid).model_dump_json()
    snapshots = {
        section: client.get(f"/datasets/{uid}/{section}").json()
        for section in ("profile", "quality", "cleaning-plan", "eda", "visualizations", "insights")
    }
    plan = request_plan(extension)
    plan_before = plan.model_dump_json()
    clean_response = client.post(f"/datasets/{uid}/clean", json=plan.model_dump(mode="json"))
    assert clean_response.status_code == 200
    response = client.get(f"/datasets/{uid}/report")
    assert response.status_code == 200, response.text
    report = Report.model_validate(response.json())
    repeated = Report.model_validate(client.get(f"/datasets/{uid}/report").json())
    assert content_json(report) == content_json(repeated)
    assert report.report_id == repeated.report_id
    assert (
        report.quality is not None
        and report.quality.model_dump(mode="json") == snapshots["quality"]
    )
    assert report.eda is not None and report.eda.model_dump(mode="json") == snapshots["eda"]
    assert report.visualizations is not None
    assert report.visualizations.model_dump(mode="json") == snapshots["visualizations"]
    assert report.cleaning.proposed_plan is not None
    assert report.cleaning.proposed_plan.model_dump(mode="json") == snapshots["cleaning-plan"]
    assert report.cleaning.execution_status == "not_available"
    assert report.cleaning.executed_action_count == 0
    cleaned = state.cleaning_service.clean(uid, plan)
    cleaned_frame = cleaned.cleaned_dataframe.copy(deep=True)
    audit = cleaned.metadata.model_dump_json()
    cleaned_report = asyncio.run(
        cast(ReportService, state.report_service).generate_cleaned(cleaned)
    )
    assert cleaned_report.cleaning.execution_status == "executed"
    assert cleaned_report.cleaning.execution_result == cleaned.metadata
    assert cleaned_report.dataset.row_count == len(cleaned_frame)
    assert cleaned_report.dataset.source.value == "cleaned"
    assert_frame_equal(cleaned.cleaned_dataframe, cleaned_frame)
    assert cleaned.metadata.model_dump_json() == audit
    assert_frame_equal(datasets.load_dataframe(uid), original)
    assert datasets.get(uid).storage_path.read_bytes() == raw
    assert datasets.get(uid).model_dump_json() == metadata
    assert plan.model_dump_json() == plan_before
    for section, snapshot in snapshots.items():
        assert client.get(f"/datasets/{uid}/{section}").json() == snapshot


def test_single_load_and_engine_passes(client: TestClient) -> None:
    uid = client.post("/datasets/upload", files={"file": ("a.csv", sample("csv"))}).json()[
        "dataset_id"
    ]
    state = cast(FastAPI, client.app).state
    datasets = state.dataset_service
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
            VisualizationEngine, "generate", autospec=True, side_effect=VisualizationEngine.generate
        ) as charts,
        patch.object(
            InsightEngine, "generate", autospec=True, side_effect=InsightEngine.generate
        ) as insights,
        patch.object(state.cleaning_service, "clean", side_effect=AssertionError("No cleaning")),
    ):
        assert client.get(f"/datasets/{uid}/report").status_code == 200
    assert (
        load.call_count
        == profile.call_count
        == eda.call_count
        == charts.call_count
        == insights.call_count
        == 1
    )


def test_missing_empty_and_error_response(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get(f"/datasets/{uuid4()}/report").status_code == 404
    assert client.get("/datasets/not-uuid/report").status_code == 422
    uid = client.post("/datasets/upload", files={"file": ("a.csv", sample("csv"))}).json()[
        "dataset_id"
    ]
    state = cast(FastAPI, client.app).state
    monkeypatch.setattr(state.dataset_service, "load_dataframe", lambda uid: pd.DataFrame())
    response = client.get(f"/datasets/{uid}/report")
    assert response.status_code == 200
    assert response.json()["dataset"]["row_count"] == 0
    with patch.object(ReportComposer, "compose", side_effect=ReportError("secret C:/private")):
        response = client.get(f"/datasets/{uid}/report")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "report_validation_error"
    assert "secret" not in response.text and "C:/private" not in response.text


@pytest.mark.parametrize("mode", ["success", "unavailable"])
def test_one_optional_provider_call(tmp_path: Path, mode: str) -> None:
    from backend.app.main import create_app

    app = create_app(
        Settings(data_dir=tmp_path, insights_llm_enabled=True, insights_llm_max_evidence_items=2)
    )
    provider = MockProvider(mode)
    app.state.insight_service.provider = provider
    with TestClient(app) as client:
        uid = client.post("/datasets/upload", files={"file": ("a.csv", sample("csv"))}).json()[
            "dataset_id"
        ]
        response = client.get(f"/datasets/{uid}/report")
    assert response.status_code == 200
    assert len(provider.calls) == 1
    result = response.json()["insights"]
    assert any(i["llm_generated"] for i in result["insights"]) == (mode == "success")


def test_report_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPORT_MAX_WARNINGS", "3")
    monkeypatch.setenv("REPORT_MAX_SCHEMA_COLUMNS", "4")
    assert Settings().report_options().max_warnings == 3
    assert Settings().report_options().max_schema_columns == 4
    monkeypatch.setenv("REPORT_MAX_WARNINGS", "-1")
    with pytest.raises(ValueError):
        Settings()
