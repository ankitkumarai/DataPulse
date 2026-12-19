"""Saved-only, isolated, bounded PDF exports and deterministic static rendering."""

from collections.abc import Iterator
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
from pypdf.generic import DictionaryObject

from backend.app.core.config import Settings
from backend.app.export.errors import ExportError
from backend.app.export.models import ExportOptions
from backend.app.export.pdf import LimitedBuffer, compose, plan
from backend.app.export.service import _RENDER_LOCK, DashboardExportService
from backend.app.export.validators import safe_filename, static_spec
from backend.app.ingestion.service import DatasetService
from backend.app.visualization.artifacts import VisualizationArtifacts
from backend.app.visualization.service import VisualizationService
from backend.tests.test_insights import rich_frame


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, insights_llm_enabled=False))) as value:
        yield value


def saved(client: TestClient, count: int = 2, extension: str = "xlsx") -> tuple[str, str]:
    stream = BytesIO()
    frame = rich_frame()
    if extension == "xlsx":
        frame.to_excel(stream, index=False)
    else:
        stream.write(frame.to_csv(index=False).encode())
    response = client.post(
        "/datasets/upload", files={"file": (f"sales.{extension}", stream.getvalue())}
    )
    assert response.status_code == 201
    uid = response.json()["dataset_id"]
    report = client.get(f"/datasets/{uid}/visualizations").json()
    widgets = [
        {
            "widget_id": str(i),
            "chart_id": c["chart_id"],
            "x": i % 2 * 6,
            "y": i // 2 * 4,
            "width": 6,
            "height": 4,
        }
        for i, c in enumerate(report["charts"][:count])
    ]
    response = client.post(
        f"/datasets/{uid}/dashboards",
        json={
            "name": "Sales overview",
            "description": "Saved chart selection",
            "widgets": widgets,
        },
    )
    assert response.status_code == 201
    return str(uid), f"/datasets/{uid}/dashboards/{response.json()['dashboard_id']}"


def test_saved_chart_presentation_and_pdf_title(client: TestClient) -> None:
    uid, url = saved(client, count=1)
    original_charts = client.get(f"/datasets/{uid}/visualizations").json()
    dashboard = client.get(url).json()
    custom = {
        **dashboard["widgets"][0],
        "title": "Customer purchase summary",
        "border_color": "#123456",
        "background_color": "#f0f0f0",
        "colors": ["#ff0000", "#00ff00"],
    }
    response = client.put(
        url,
        json={
            "version": dashboard["version"],
            "name": dashboard["name"],
            "widgets": [custom],
        },
    )
    assert response.status_code == 200
    assert client.get(url).json()["widgets"] == [custom]
    download = client.get(url + "/export/pdf")
    assert download.status_code == 200
    text = " ".join(page.extract_text() for page in PdfReader(BytesIO(download.content)).pages)
    assert "Customer purchase summary" in text
    assert client.get(f"/datasets/{uid}/visualizations").json() == original_charts


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_download_read_only(
    client: TestClient, extension: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, url = saved(client, extension=extension)
    state = cast(FastAPI, client.app).state
    datasets = cast(DatasetService, state.dataset_service)
    stored = datasets.get(UUID(uid))
    original = stored.storage_path.read_bytes()
    before = client.get(url).json()
    snapshots = {
        name: client.get(f"/datasets/{uid}/{name}").json()
        for name in (
            "profile",
            "quality",
            "cleaning-plan",
            "eda",
            "visualizations",
            "insights",
            "report",
        )
    }

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Export attempted to rerun analysis or load raw data")

    with monkeypatch.context() as patch:
        patch.setattr(DatasetService, "load_dataframe", forbidden)
        patch.setattr(VisualizationService, "generate", forbidden)
        response = client.get(url + "/export/pdf?expected_version=1")
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert response.headers["content-type"] == "application/pdf"
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="dataforge-ai-Sales-overview.pdf"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    document = PdfReader(BytesIO(response.content))
    assert len(document.pages) == int(response.headers["x-export-page-count"])
    text = " ".join(page.extract_text() for page in document.pages)
    assert "Sales overview" in text and uid in text and "Saved version 1" in text
    assert str(stored.storage_path) not in text
    root = cast(DictionaryObject, document.trailer["/Root"])
    assert "/OpenAction" not in root
    assert "/JavaScript" not in root
    assert client.get(url).json() == before
    assert stored.storage_path.read_bytes() == original
    for name, snapshot in snapshots.items():
        after = client.get(f"/datasets/{uid}/{name}").json()
        if name == "report":
            snapshot.pop("generated_at")
            after.pop("generated_at")
        assert after == snapshot


def test_visualization_pdf_contains_every_generated_chart(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, _ = saved(client)
    state = cast(FastAPI, client.app).state
    artifacts = cast(VisualizationService, state.visualization_service).artifacts
    report = artifacts.get(UUID(uid))
    assert report is not None and report.charts

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Visualization export attempted to rerun analysis or load raw data")

    with monkeypatch.context() as patch:
        patch.setattr(DatasetService, "load_dataframe", forbidden)
        patch.setattr(VisualizationService, "generate", forbidden)
        response = client.get(f"/datasets/{uid}/visualizations/export/pdf")

    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["x-visualization-count"] == str(len(report.charts))
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="dataforge-ai-sales-visualizations.pdf"'
    )
    document = PdfReader(BytesIO(response.content))
    text = " ".join(page.extract_text() for page in document.pages)
    assert "Generated visualizations" in text
    assert "Saved version" not in text
    for chart in report.charts:
        assert chart.title in text


def test_full_report_pdf_contains_all_report_sections(client: TestClient) -> None:
    uid, _ = saved(client)
    report = client.get(f"/datasets/{uid}/report").json()
    response = client.get(f"/datasets/{uid}/report/export/pdf")

    assert response.status_code == 200, response.text if response.status_code != 200 else ""
    assert response.content.startswith(b"%PDF-")
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == (
        'attachment; filename="dataforge-ai-sales-full-report.pdf"'
    )
    assert response.headers["x-report-id"] == report["report_id"]
    document = PdfReader(BytesIO(response.content))
    assert len(document.pages) == int(response.headers["x-export-page-count"])
    first_page = " ".join((document.pages[0].extract_text() or "").split())
    assert "Complete analytical report" in first_page
    assert "Dataset overview" in first_page
    text = " ".join(page.extract_text() for page in document.pages)
    for heading in (
        "Dataset overview",
        "Schema / Profile",
        "Data quality",
        "Cleaning",
        "Exploratory analysis",
        "Visualizations",
        "Insights",
        "Summary",
        "Warnings",
        "Limitations",
        "Report details",
    ):
        assert heading in text
    for chart in report["visualizations"]["charts"]:
        assert chart["title"] in text
    chart_titles = [chart["title"] for chart in report["visualizations"]["charts"]]
    chart_pages = [
        page.extract_text() or ""
        for page in document.pages
        if "Visualizations" in (page.extract_text() or "")
        and "EVIDENCE AND INTERPRETATION" not in (page.extract_text() or "")
    ]
    assert all(sum(title in page for title in chart_titles) <= 4 for page in chart_pages)
    if len(chart_titles) >= 4:
        assert any(sum(title in page for title in chart_titles) == 4 for page in chart_pages)


@pytest.mark.parametrize("count", [0, 1, 2, 4, 30])
def test_layout_and_all_chart_types(client: TestClient, count: int) -> None:
    uid, url = saved(client, count)
    state = cast(FastAPI, client.app).state
    exporter = cast(DashboardExportService, state.dashboard_export_service)
    dashboard = state.dashboard_service.get(UUID(uid), UUID(url.rsplit("/", 1)[1]))
    report = cast(VisualizationService, state.visualization_service).artifacts.get(UUID(uid))
    assert report is not None
    charts = {c.chart_id: c for c in report.charts}
    specs = {key: static_spec(value) for key, value in charts.items()}
    placements, pages = plan(dashboard, charts, specs, "sales.xlsx", ExportOptions())
    assert [p.widget_id for p in placements] == [w.widget_id for w in dashboard.widgets]
    for item in placements:
        assert item.top + item.height <= 841.89 - 46
        assert item.x + item.width <= 595.28 - 36 + 0.01
    for i, left in enumerate(placements):
        for right in placements[i + 1 :]:
            if left.page == right.page:
                assert left.top + left.height <= right.top or left.x + left.width <= right.x
    if count == 2:
        assert placements[0].top == placements[1].top
    if count == 30:
        assert pages > 1
        assert {c.chart_type.value for c in charts.values()} == {
            "bar",
            "box",
            "histogram",
            "scatter",
            "line",
            "missingness_bar",
            "correlation_heatmap",
            "area",
        }
    fixed = datetime(2026, 9, 19, tzinfo=UTC)
    result = exporter.export(UUID(uid), dashboard.dashboard_id, generated_at=fixed)
    document = PdfReader(BytesIO(result.content))
    assert len(document.pages) == pages
    if count == 0:
        assert "no charts" in document.pages[0].extract_text()
    if count == 1:
        assert (
            exporter.export(UUID(uid), dashboard.dashboard_id, generated_at=fixed).content
            == result.content
        )


def test_scope_versions_and_request_limits(client: TestClient) -> None:
    _, url = saved(client)
    other, _ = saved(client, 0)
    for path, status in (
        (url.replace(url.split("/")[2], other) + "/export/pdf", 404),
        (f"/datasets/{uuid4()}/dashboards/{uuid4()}/export/pdf", 404),
        (url + "/export/pdf?expected_version=2", 409),
        (url + "/export/pdf?expected_version=0", 422),
        ("/datasets/invalid/dashboards/invalid/export/pdf", 422),
    ):
        assert client.get(path).status_code == status
    assert client.request("GET", url + "/export/pdf", content=b"x" * 1_000_000).status_code == 400
    assert client.post(url + "/export/pdf", json={"plotly_spec": {}}).status_code == 405


def test_cache_failure_and_missing_chart(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, url = saved(client)
    artifacts = cast(
        VisualizationService, cast(FastAPI, client.app).state.visualization_service
    ).artifacts
    report = artifacts.get(UUID(uid))
    assert report is not None
    monkeypatch.setattr(artifacts, "get", lambda _: None)
    assert client.get(url + "/export/pdf").status_code == 409
    monkeypatch.setattr(
        artifacts, "get", lambda _: report.model_copy(update={"dataset_id": uuid4()})
    )
    assert client.get(url + "/export/pdf").json()["detail"]["code"] == "export_chart_scope"
    monkeypatch.setattr(artifacts, "get", lambda _: report.model_copy(update={"charts": ()}))
    assert client.get(url + "/export/pdf").json()["detail"]["code"] == "export_chart_missing"
    _, empty = saved(client, 0)
    assert client.get(empty + "/export/pdf").status_code == 200


def test_cache_lru_bounds_and_copies(client: TestClient) -> None:
    uid, _ = saved(client)
    report = cast(
        VisualizationService, cast(FastAPI, client.app).state.visualization_service
    ).artifacts.get(UUID(uid))
    assert report is not None
    cache = VisualizationArtifacts(max_entries=2)
    second, third = uuid4(), uuid4()
    cache.remember(report)
    cache.remember(report.model_copy(update={"dataset_id": second}))
    copied = cache.get(UUID(uid))
    assert copied is not None
    copied.charts[0].plotly_spec.clear()
    assert cache.get(UUID(uid)) == report
    cache.remember(report.model_copy(update={"dataset_id": third}))
    assert cache.get(second) is None and cache.get(third) is not None
    tiny = VisualizationArtifacts(max_bytes=1)
    tiny.remember(report)
    assert tiny.get(UUID(uid)) is None
    cache.remember(report.model_copy(update={"dataset_id": second, "source": "cleaned"}))
    assert cache.get(second) is None
    with pytest.raises(ValueError):
        VisualizationArtifacts(max_entries=0)


@pytest.mark.parametrize(
    "bad",
    [
        {"data": [{"type": "image", "source": "https://example.com/private"}], "layout": {}},
        {"data": [{"type": "bar", "x": [1], "y": [float("nan")]}], "layout": {}},
        {"data": [{"type": "bar", "x": [1], "y": [1]}], "layout": {"images": []}},
        {
            "data": [
                {
                    "type": "scatter",
                    "mode": "markers",
                    "connectgaps": False,
                    "x": [1] * 10001,
                    "y": [1] * 10001,
                }
            ],
            "layout": {},
        },
    ],
)
def test_invalid_chart_rejected(client: TestClient, bad: dict[str, object]) -> None:
    uid, _ = saved(client)
    report = cast(
        VisualizationService, cast(FastAPI, client.app).state.visualization_service
    ).artifacts.get(UUID(uid))
    assert report is not None
    with pytest.raises(ExportError, match="static exporter"):
        static_spec(report.charts[0].model_copy(update={"plotly_spec": bad}))


def test_bounded_failures_and_lock_cleanup(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, url = saved(client, 30)
    state = cast(FastAPI, client.app).state
    exporter = cast(DashboardExportService, state.dashboard_export_service)
    exporter.options = ExportOptions(max_pages=1)
    assert client.get(url + "/export/pdf").json()["detail"]["code"] == "export_page_limit"
    exporter.options = ExportOptions()
    with _RENDER_LOCK:
        assert client.get(url + "/export/pdf").status_code == 429

    def broken(*args: object, **kwargs: object) -> bytes:
        raise RuntimeError("private path and secret")

    with monkeypatch.context() as patch:
        patch.setattr("backend.app.export.service.compose", broken)
        failure = client.get(url + "/export/pdf")
        assert failure.status_code == 422 and "private" not in failure.text
    assert not _RENDER_LOCK.locked()
    dashboard = state.dashboard_service.get(UUID(uid), UUID(url.rsplit("/", 1)[1]))
    with pytest.raises(ExportError) as error:
        compose(dashboard, "sales.xlsx", datetime.now(UTC), (), 1, {}, ExportOptions(), 0)
    assert error.value.code == "export_timeout"
    with LimitedBuffer(3) as buffer:
        buffer.write(b"123")
        with pytest.raises(ExportError) as error:
            buffer.write(b"4")
        assert error.value.code == "export_size_limit"


@pytest.mark.parametrize(
    "name", ["../../secret", "CON", 'name\r\n"header', "中文", "x" * 1000, "$() <script>"]
)
def test_filename_is_portable(name: str) -> None:
    import re

    assert re.fullmatch(r"dataforge-ai-[A-Za-z0-9_-]{1,64}\.pdf", safe_filename(name))


def test_corrupt_saved_dashboard_is_revalidated(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, url = saved(client)
    state = cast(FastAPI, client.app).state
    dashboard = state.dashboard_service.get(UUID(uid), UUID(url.rsplit("/", 1)[1]))
    invalid = dashboard.model_copy(
        update={"widgets": (dashboard.widgets[0].model_copy(update={"width": 999}),)}
    )
    monkeypatch.setattr(state.dashboard_service, "get", lambda *args: invalid)
    response = client.get(url + "/export/pdf")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "export_render_failed"


def test_literal_metadata_and_readability_limits(client: TestClient) -> None:
    uid, url = saved(client, 1)
    original = client.get(url).json()
    name = "../CON <script> $x$ &amp;"
    update = client.put(
        url,
        json={
            "name": name,
            "description": "Literal text",
            "version": 1,
            "widgets": original["widgets"],
        },
    )
    assert update.status_code == 200
    response = client.get(url + "/export/pdf")
    assert response.status_code == 200
    document = PdfReader(BytesIO(response.content))
    assert name in document.pages[0].extract_text()
    assert document.metadata is not None and document.metadata.title == name
    assert "/" not in response.headers["content-disposition"].split('filename="')[1]
    state = cast(FastAPI, client.app).state
    dashboard = state.dashboard_service.get(UUID(uid), UUID(url.rsplit("/", 1)[1]))
    report = cast(VisualizationService, state.visualization_service).artifacts.get(UUID(uid))
    assert report is not None
    chart = report.charts[0].model_copy(update={"description": "long notes " * 1000})
    with pytest.raises(ExportError) as error:
        plan(
            dashboard,
            {chart.chart_id: chart},
            {chart.chart_id: static_spec(chart)},
            "sales.xlsx",
            ExportOptions(),
        )
    assert error.value.code == "export_readability_limit"
