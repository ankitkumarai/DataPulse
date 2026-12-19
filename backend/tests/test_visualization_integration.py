"""Upload-to-dashboard/report/PDF/Ask integration for the enhanced artifacts."""

from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.app.core.config import Settings
from backend.tests.test_visualization_intelligence import example


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
@pytest.mark.parametrize(
    "name", ["employee", "student", "sales", "simple", "missing", "wide", "cardinality"]
)
def test_uploaded_visualization_workflow(tmp_path: Path, name: str, extension: str) -> None:
    from backend.app.main import create_app

    if name in {"employee", "student", "sales"}:
        frame = example(name)
    elif name == "simple":
        frame = pd.DataFrame({"age": np.arange(100) + 20, "group": ["A", "B"] * 50})
    elif name == "missing":
        frame = pd.DataFrame({"amount": [1.0, 2, 3, None] * 20, "group": ["A", "B"] * 40})
    elif name == "wide":
        frame = pd.DataFrame({f"value{i}": np.arange(80) * (i + 1) for i in range(105)})
    else:
        frame = pd.DataFrame({"category": [f"category-{i}" for i in range(50)] * 3})
    stream = BytesIO()
    if extension == "csv":
        stream.write(frame.to_csv(index=False).encode())
    else:
        frame.to_excel(stream, index=False)
    with TestClient(create_app(Settings(data_dir=tmp_path, insights_llm_enabled=False))) as client:
        uploaded = client.post(
            "/datasets/upload", files={"file": (f"{name}.{extension}", stream.getvalue())}
        )
        assert uploaded.status_code == 201
        uid = uploaded.json()["dataset_id"]
        base = f"/datasets/{uid}"
        response = client.get(base + "/visualizations")
        assert response.status_code == 200, response.text
        visualizations = response.json()
        assert client.get(base + "/visualizations").json() == visualizations
        selected = visualizations["charts"]
        assert len(selected) <= 20
        kinds = {c["chart_type"] for c in selected}
        if name in {"employee", "student", "sales"}:
            assert {"histogram", "donut", "bar", "scatter", "correlation_heatmap"} <= kinds
        if name == "cardinality":
            assert not selected
        if name == "simple":
            assert not kinds & {"area", "line", "scatter", "correlation_heatmap"}
        if name == "missing" and extension == "xlsx":
            assert "missingness_bar" in kinds
        if name not in {"employee", "student", "sales"}:
            return
        report = client.get(base + "/report")
        assert report.status_code == 200, report.text
        assert "correlation_heatmap" in report.text
        assert client.get(base + "/insights").status_code == 200
        widgets = [
            {
                "widget_id": str(i),
                "chart_id": c["chart_id"],
                "x": i % 2 * 6,
                "y": i // 2 * 4,
                "width": 6,
                "height": 4,
            }
            for i, c in enumerate(selected)
        ]
        saved = client.post(
            base + "/dashboards", json={"name": "Visualization review", "widgets": widgets}
        )
        assert saved.status_code == 201, saved.text
        url = base + "/dashboards/" + saved.json()["dashboard_id"]
        assert client.get(url).json() == saved.json()
        pdf = client.get(url + "/export/pdf?expected_version=1")
        assert pdf.status_code == 200, pdf.text if pdf.status_code != 200 else ""
        document = PdfReader(BytesIO(pdf.content))
        assert document.pages
        text = " ".join(p.extract_text() for p in document.pages)
        assert "Numeric feature correlation" in text
        answer = client.post(base + "/ask", json={"question": "Show correlation_heatmap charts"})
        assert answer.status_code == 200, answer.text
        assert "correlation_heatmap" in answer.text
        assert "unsupported" not in answer.json().get("status", "")
