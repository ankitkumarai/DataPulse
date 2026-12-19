"""Real HTTP Phase 9 lifecycle verification using isolated temporary storage."""

import asyncio
import json
import logging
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
from backend.app.reports.models import Report
from backend.app.reports.serializer import content_json, safe_dump
from backend.tests.test_cleaning_api import request_plan, sample


def main() -> None:
    os.environ["DEBUG"] = "false"
    from backend.app.main import create_app

    root = (Path(__file__).resolve().parents[1] / ".pytest_cache").resolve()
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="live-reports-", dir=root) as directory:
        scratch = Path(directory).resolve()
        assert scratch.is_relative_to(root)
        app = create_app(Settings(data_dir=scratch, debug=False))
        logging.getLogger("httpx").setLevel(logging.WARNING)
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
                    upload = client.post(
                        "/datasets/upload", files={"file": (f"live.{extension}", raw)}
                    )
                    assert upload.status_code == 201
                    uid = UUID(upload.json()["dataset_id"])
                    base = f"/datasets/{uid}"
                    datasets = app.state.dataset_service
                    frame = datasets.load_dataframe(uid).copy(deep=True)
                    stored = datasets.get(uid)
                    metadata_before = stored.model_dump_json()
                    snapshots = {}
                    for section in ("profile", "quality", "cleaning-plan"):
                        response = client.get(base + "/" + section)
                        assert response.status_code == 200
                        snapshots[section] = response.json()
                    plan = request_plan(extension)
                    before_plan = plan.model_dump_json()
                    assert (
                        client.post(base + "/clean", json=plan.model_dump(mode="json")).status_code
                        == 200
                    )
                    for section in ("eda", "visualizations", "insights"):
                        response = client.get(base + "/" + section)
                        assert response.status_code == 200
                        snapshots[section] = response.json()
                    response = client.get(base + "/report")
                    assert response.status_code == 200, response.text
                    report = Report.model_validate(response.json())
                    repeated = Report.model_validate(client.get(base + "/report").json())
                    assert content_json(report) == content_json(repeated)
                    assert report.report_id == repeated.report_id
                    assert report.cleaning.execution_status == "not_available"
                    for section in ("quality", "eda", "visualizations"):
                        assert (
                            getattr(report, section).model_dump(mode="json") == snapshots[section]
                        )
                    assert report.cleaning.proposed_plan is not None
                    assert (
                        report.cleaning.proposed_plan.model_dump(mode="json")
                        == snapshots["cleaning-plan"]
                    )
                    rendered = safe_dump(report)
                    assert "storage_path" not in rendered and str(scratch) not in rendered
                    json.dumps(json.loads(rendered), allow_nan=False)
                    cleaned = app.state.cleaning_service.clean(uid, plan)
                    cleaned_frame = cleaned.cleaned_dataframe.copy(deep=True)
                    audit = cleaned.metadata.model_dump_json()
                    cleaned_report = asyncio.run(app.state.report_service.generate_cleaned(cleaned))
                    assert cleaned_report.cleaning.execution_result == cleaned.metadata
                    assert cleaned_report.dataset.row_count == len(cleaned_frame)
                    assert_frame_equal(cleaned.cleaned_dataframe, cleaned_frame)
                    assert cleaned.metadata.model_dump_json() == audit
                    assert plan.model_dump_json() == before_plan
                    assert stored.storage_path.read_bytes() == raw
                    assert stored.model_dump_json() == metadata_before
                    assert_frame_equal(datasets.load_dataframe(uid), frame)
                    for section, snapshot in snapshots.items():
                        assert client.get(base + "/" + section).json() == snapshot
                    print(
                        f"{extension.upper()}: full pipeline through report; artifact equality, "
                        "determinism, finite JSON, missing execution, "
                        "cleaned audit, read-only: PASS"
                    )
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


if __name__ == "__main__":
    main()
