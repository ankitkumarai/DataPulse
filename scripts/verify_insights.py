"""Real localhost CSV/XLSX lifecycle verification; no external provider or persistent data."""

import asyncio
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from uuid import UUID

import httpx
import uvicorn
from pandas.testing import assert_frame_equal

from backend.app.core.config import Settings
from backend.app.insights.models import InsightOptions
from backend.app.insights.service import InsightService
from backend.tests.test_cleaning_api import request_plan, sample
from backend.tests.test_insights import MockProvider


def main() -> None:
    os.environ["DEBUG"] = "false"
    from backend.app.main import create_app

    workspace = Path(__file__).resolve().parents[1]
    temporary_root = (workspace / ".pytest_cache").resolve()
    temporary_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="live-insights-", dir=temporary_root) as directory:
        scratch = Path(directory).resolve()
        assert scratch.is_relative_to(temporary_root)
        app = create_app(Settings(data_dir=scratch, debug=False))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as client:
                for extension in ("csv", "xlsx"):
                    raw = sample(extension)
                    uploaded = client.post(
                        "/datasets/upload", files={"file": (f"live.{extension}", raw)}
                    )
                    assert uploaded.status_code == 201
                    uid = UUID(uploaded.json()["dataset_id"])
                    base = f"/datasets/{uid}"
                    datasets = app.state.dataset_service
                    original = datasets.load_dataframe(uid).copy(deep=True)
                    stored = datasets.get(uid)
                    metadata = stored.model_dump_json()
                    snapshots = {}
                    for suffix in ("profile", "quality", "cleaning-plan"):
                        response = client.get(base + "/" + suffix)
                        assert response.status_code == 200
                        snapshots[suffix] = response.json()
                    plan = request_plan(extension)
                    plan_before = plan.model_dump_json()
                    cleaned_response = client.post(
                        base + "/clean", json=plan.model_dump(mode="json")
                    )
                    assert cleaned_response.status_code == 200
                    for suffix in ("eda", "visualizations"):
                        response = client.get(base + "/" + suffix)
                        assert response.status_code == 200
                        snapshots[suffix] = response.json()
                    response = client.get(base + "/insights")
                    assert response.status_code == 200
                    deterministic = response.json()
                    assert deterministic == client.get(base + "/insights").json()
                    assert 0 < deterministic["generated_insight_count"] <= 30
                    json.dumps(deterministic, allow_nan=False)
                    for mode in ("success", "claim", "unavailable", "malformed"):
                        provider = MockProvider(mode)
                        app.state.insight_service = InsightService(
                            datasets,
                            InsightOptions(llm_enabled=True, llm_max_evidence_items=3),
                            provider,
                        )
                        result = client.get(base + "/insights")
                        assert result.status_code == 200
                        body = result.json()
                        assert len(provider.calls) == 1
                        assert any(i["llm_generated"] for i in body["insights"]) == (
                            mode == "success"
                        )
                        if mode != "success":
                            assert body["insights"] == deterministic["insights"]
                        assert "North" not in provider.calls[0]["payload"]
                        assert str(scratch) not in provider.calls[0]["payload"]
                        json.dumps(body, allow_nan=False)
                    app.state.insight_service = InsightService(datasets)
                    cleaned = app.state.cleaning_service.clean(uid, plan)
                    frame_before = cleaned.cleaned_dataframe.copy(deep=True)
                    audit_before = cleaned.metadata.model_dump_json()
                    charts = app.state.visualization_service.generate_cleaned(cleaned)
                    report = asyncio.run(
                        app.state.insight_service.generate_cleaned(cleaned, charts=charts)
                    )
                    assert report.source.value == "cleaned"
                    assert_frame_equal(cleaned.cleaned_dataframe, frame_before)
                    assert cleaned.metadata.model_dump_json() == audit_before
                    assert_frame_equal(datasets.load_dataframe(uid), original)
                    assert stored.storage_path.read_bytes() == raw
                    assert stored.model_dump_json() == metadata
                    assert plan.model_dump_json() == plan_before
                    for suffix, snapshot in snapshots.items():
                        assert client.get(base + "/" + suffix).json() == snapshot
                    print(
                        f"{extension.upper()}: full HTTP pipeline, "
                        "deterministic/read-only/finite/bounded, "
                        "mock success/rejection/fallback, cleaned snapshot: PASS"
                    )
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


if __name__ == "__main__":
    main()
