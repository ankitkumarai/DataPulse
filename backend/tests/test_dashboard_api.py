"""Live typed API, IDOR, reference checks, body limits and immutable analytical data."""

from collections.abc import Iterator
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.dashboard.models import Dashboard, DashboardCollection
from backend.app.ingestion.service import DatasetService
from backend.app.visualization.models import VisualizationReport
from backend.app.visualization.service import VisualizationService
from backend.tests.test_cleaning_api import sample


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, insights_llm_enabled=False))) as client:
        yield client


def upload(client: TestClient, extension: str = "xlsx") -> str:
    response = client.post(
        "/datasets/upload", files={"file": (f"sample.{extension}", sample(extension))}
    )
    assert response.status_code == 201
    return str(response.json()["dataset_id"])


def body(chart_id: str) -> dict[str, object]:
    return {
        "name": "Sales overview",
        "description": "Generated charts only",
        "widgets": [
            {"widget_id": "widget-1", "chart_id": chart_id, "x": 0, "y": 0, "width": 6, "height": 4}
        ],
    }


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_lifecycle_and_immutability(
    client: TestClient, extension: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = upload(client, extension)
    base = f"/datasets/{uid}/dashboards"
    datasets = cast(DatasetService, cast(FastAPI, client.app).state.dataset_service)
    stored = datasets.get(UUID(uid))
    raw = stored.storage_path.read_bytes()
    snapshots = {
        suffix: client.get(f"/datasets/{uid}/{suffix}").json()
        for suffix in (
            "profile",
            "quality",
            "cleaning-plan",
            "eda",
            "visualizations",
            "insights",
            "report",
        )
    }
    spec = VisualizationReport.model_validate(snapshots["visualizations"])
    assert spec.charts
    response = client.post(base, json=body(spec.charts[0].chart_id))
    assert response.status_code == 201
    saved = Dashboard.model_validate(response.json())
    url = f"{base}/{saved.dashboard_id}"
    assert saved.version == 1
    assert "plotly_spec" not in response.text and "storage_path" not in response.text
    listing = DashboardCollection.model_validate(client.get(base).json())
    assert listing.dashboards == (saved,) and listing.limits.grid_columns == 12
    assert client.get(url).json() == response.json()
    assert client.post(base, json={"name": "Second"}).status_code == 201
    bad = {**body("unknown"), "version": 1}
    assert client.put(url, json=bad).status_code == 404
    assert client.get(url).json() == response.json()
    update = client.put(url, json={**body(spec.charts[0].chart_id), "name": "Edited", "version": 1})
    assert update.status_code == 200 and update.json()["version"] == 2
    assert client.put(url, json={"name": "Stale", "version": 1}).status_code == 409
    assert client.get(url).json() == update.json()
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404
    assert stored.storage_path.read_bytes() == raw
    assert datasets.get(UUID(uid)) == stored
    for suffix, before in snapshots.items():
        after = client.get(f"/datasets/{uid}/{suffix}").json()
        if suffix == "report":
            # Only generation time may change; content identity and all analytical sections match.
            before.pop("generated_at", None)
            after.pop("generated_at", None)
        assert before == after

    def forbidden(self: VisualizationService, dataset_id: UUID) -> VisualizationReport:
        pytest.fail("Configuration reads and empty saves must not regenerate visualizations")

    monkeypatch.setattr(VisualizationService, "generate", forbidden)
    empty = client.post(base, json={})
    assert empty.status_code == 201
    assert client.get(base).status_code == 200
    assert client.get(f"{base}/{empty.json()['dashboard_id']}").status_code == 200


def test_scope_unknown_and_foreign_references(client: TestClient) -> None:
    first = upload(client)
    second = upload(client)
    base = f"/datasets/{first}/dashboards"
    chart = client.get(f"/datasets/{first}/visualizations").json()["charts"][0]["chart_id"]
    own = client.post(base, json=body(chart))
    assert own.status_code == 201
    foreign = f"/datasets/{second}/dashboards/{own.json()['dashboard_id']}"
    assert client.get(foreign).status_code == 404
    assert client.put(foreign, json={"version": 1}).status_code == 404
    assert client.delete(foreign).status_code == 404
    # Same generic response for foreign and unknown IDs; no unrelated dataset lookup or leak.
    otherbase = f"/datasets/{second}/dashboards"
    unknown = client.post(otherbase, json=body("unknown"))
    foreignchart = client.post(otherbase, json=body(chart))
    assert unknown.status_code == foreignchart.status_code == 404
    assert unknown.json() == foreignchart.json()
    assert client.get(otherbase).json()["dashboards"] == []
    assert client.get(f"/datasets/{uuid4()}/dashboards").status_code == 404
    assert client.get("/datasets/not-a-uuid/dashboards").status_code == 422
    assert client.get(f"{base}/invalid").status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"name": " "},
        {"name": "x" * 101},
        {"description": "x" * 1001},
        {"dataset_id": str(uuid4())},
        {"widgets": [{"chart_id": "unknown"}]},
        {"widgets": [], "plotly_spec": {"data": []}},
        {"__proto__": {"polluted": True}},
    ],
)
def test_bad_payloads_never_persist(client: TestClient, payload: dict[str, object]) -> None:
    base = f"/datasets/{upload(client)}/dashboards"
    assert client.post(base, json=payload).status_code == 422
    assert client.get(base).json()["dashboards"] == []


def test_malformed_and_streaming_body_limits(client: TestClient) -> None:
    base = f"/datasets/{upload(client)}/dashboards"
    assert (
        client.post(
            base, content="{broken", headers={"content-type": "application/json"}
        ).status_code
        == 422
    )
    oversized = b'{"name":"' + b"a" * 65536 + b'"}'
    assert (
        client.post(
            base, content=oversized, headers={"content-type": "application/json"}
        ).status_code
        == 413
    )
    assert (
        client.post(
            base,
            content=iter([oversized[:20000], oversized[20000:]]),
            headers={"content-type": "application/json"},
        ).status_code
        == 413
    )
    assert client.get(base).json()["dashboards"] == []


def test_report_scope_guard_and_single_validation_generation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = upload(client)
    service = cast(VisualizationService, cast(FastAPI, client.app).state.visualization_service)
    report = service.generate(UUID(uid))
    snapshot = report.model_dump_json()
    calls = []

    def supplied(self: VisualizationService, dataset_id: UUID) -> VisualizationReport:
        calls.append(dataset_id)
        return report

    monkeypatch.setattr(VisualizationService, "generate", supplied)
    base = f"/datasets/{uid}/dashboards"
    assert client.post(base, json=body(report.charts[0].chart_id)).status_code == 201
    assert calls == [UUID(uid)] and report.model_dump_json() == snapshot
    report = report.model_copy(update={"dataset_id": uuid4()})
    assert client.post(base, json=body(report.charts[0].chart_id)).status_code == 409


def test_deleted_dataset_inaccessible_and_independent_apps(
    client: TestClient, tmp_path: Path
) -> None:
    from backend.app.main import create_app

    uid = upload(client)
    base = f"/datasets/{uid}/dashboards"
    saved = client.post(base, json={}).json()
    url = f"{base}/{saved['dashboard_id']}"
    with TestClient(create_app(Settings(data_dir=tmp_path))) as restarted:
        assert restarted.get(url).status_code == 404
    assert client.delete(f"/datasets/{uid}").status_code == 204
    assert client.get(url).status_code == 404
    assert client.get(base).status_code == 404
