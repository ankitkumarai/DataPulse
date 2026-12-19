"""Isolated, real ingestion-to-PDF/Ask pipeline; no running server required."""

from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.app.evaluation.ask_benchmarks import questions
from backend.app.evaluation.assertions import Recorder
from backend.app.evaluation.datasets import corpus, frame
from backend.app.evaluation.security import adversarial, limits
from backend.app.evaluation.settings import evaluation_settings


def upload(client: TestClient, spec: dict[str, Any]) -> str:
    stream = BytesIO()
    frame(spec).to_excel(stream, index=False)
    response = client.post(
        "/datasets/upload", files={"file": ("evaluation.xlsx", stream.getvalue())}
    )
    response.raise_for_status()
    return str(response.json()["dataset_id"])


def golden(directory: Path, rec: Recorder) -> None:
    from backend.app.main import create_app

    app = create_app(evaluation_settings(directory))
    with TestClient(app) as client:
        for name in ("clean_numeric", "missingness", "duplicates", "single_row", "ask_sales"):
            spec = corpus()[name]
            uid = upload(client, spec)
            prefix = f"/datasets/{uid}"
            snapshots = {}
            for section in (
                "profile",
                "quality",
                "cleaning-plan",
                "eda",
                "visualizations",
                "insights",
                "report",
            ):
                response = client.get(f"{prefix}/{section}")
                rec.check("report", name, f"golden/{section}/http", 200, response.status_code)
                snapshots[section] = response.json()
            rec.check(
                "profiling",
                name,
                "golden/ingested_rows",
                spec["row_count"],
                snapshots["profile"]["row_count"],
            )
            rec.check(
                "report",
                name,
                "golden/shape_consistency",
                [spec["row_count"]] * 3,
                [
                    snapshots["profile"]["row_count"],
                    snapshots["eda"]["row_count"],
                    snapshots["report"]["dataset"]["row_count"],
                ],
            )
            # Use the actual domain plan's explicit APPLY-only conversion.
            from backend.app.decision.models import CleaningPlan

            plan = CleaningPlan.model_validate(snapshots["cleaning-plan"]).to_execution_plan()
            clean = client.post(prefix + "/clean", json=plan.model_dump(mode="json"))
            rec.check("cleaning", name, "golden/clean", 200, clean.status_code)
            rec.check(
                "cleaning",
                name,
                "golden/original_preserved",
                True,
                client.get(prefix + "/profile").json() == snapshots["profile"],
            )
            charts = snapshots["visualizations"]["charts"]
            widgets = [
                dict(
                    widget_id=f"w{i}",
                    chart_id=c["chart_id"],
                    x=(i % 2) * 6,
                    y=(i // 2) * 4,
                    width=6,
                    height=4,
                )
                for i, c in enumerate(charts[:2])
            ]
            config = dict(
                name="Evaluation dashboard",
                description="Synthetic golden fixture",
                widgets=list(reversed(widgets)),
            )
            created = client.post(prefix + "/dashboards", json=config)
            rec.check("dashboard", name, "create", 201, created.status_code)
            saved = created.json()
            url = prefix + "/dashboards/" + saved["dashboard_id"]
            rec.check(
                "dashboard",
                name,
                "layout_order",
                [
                    dict(w, title=None, border_color=None, background_color=None, colors=None)
                    for w in widgets
                ],
                saved["widgets"],
            )
            rec.check(
                "determinism",
                name,
                "dashboard",
                saved,
                client.get(url).json(),
                metric="structurally_identical",
            )
            pdf = client.get(url + "/export/pdf?expected_version=1")
            rec.check("pdf", name, "http", 200, pdf.status_code)
            rec.check(
                "pdf",
                name,
                "signature",
                True,
                pdf.content.startswith(b"%PDF-") and len(pdf.content) > 100,
            )
            if pdf.status_code == 200:
                document = PdfReader(BytesIO(pdf.content))
                text = " ".join(page.extract_text() for page in document.pages)
                rec.check(
                    "pdf", name, "metadata", True, "Evaluation dashboard" in text and uid in text
                )
                rec.check(
                    "pdf",
                    name,
                    "page_count",
                    True,
                    1
                    <= len(document.pages)
                    <= app.state.dashboard_export_service.options.max_pages,
                )
                rec.check(
                    "pdf",
                    name,
                    "widget_count",
                    True,
                    f"{len(widgets)} charts" in text,
                )
                rec.check(
                    "pdf", name, "widget_titles", True, all(c["title"] in text for c in charts[:2])
                )
            invalid = {
                **config,
                "widgets": [
                    dict(widget_id="bad", chart_id="missing", x=11, y=0, width=6, height=4)
                ],
            }
            rec.check(
                "dashboard",
                name,
                "invalid_geometry",
                422,
                client.post(prefix + "/dashboards", json=invalid).status_code,
            )
            updated = client.put(url, json={**config, "version": 1})
            rec.check("dashboard", name, "update", 200, updated.status_code)
            rec.check(
                "dashboard",
                name,
                "version_conflict",
                409,
                client.put(url, json={**config, "version": 1}).status_code,
            )
            rec.check(
                "pdf",
                name,
                "version_conflict",
                409,
                client.get(url + "/export/pdf?expected_version=1").status_code,
            )
            foreign = upload(client, corpus()["constant"])
            rec.check(
                "security",
                name,
                "cross_dataset_dashboard",
                404,
                client.get(url.replace(uid, foreign)).status_code,
            )
            rec.check(
                "security",
                name,
                "cross_dataset_export",
                404,
                client.get(url.replace(uid, foreign) + "/export/pdf").status_code,
            )
            if widgets:
                rec.check(
                    "security",
                    name,
                    "cross_dataset_chart",
                    404,
                    client.post(f"/datasets/{foreign}/dashboards", json=config).status_code,
                )
            empty = client.post(prefix + "/dashboards", json={"name": "../../evil\\name"}).json()
            empty_pdf = client.get(prefix + "/dashboards/" + empty["dashboard_id"] + "/export/pdf")
            rec.check("pdf", name, "empty_dashboard", 200, empty_pdf.status_code)
            disposition = empty_pdf.headers.get("content-disposition", "")
            rec.check(
                "pdf",
                name,
                "safe_filename",
                True,
                ".." not in disposition and "\\" not in disposition and "/" not in disposition,
            )
            rec.check("dashboard", name, "delete", 204, client.delete(url).status_code)
            rec.check(
                "dashboard",
                name,
                "artifacts_unchanged",
                True,
                client.get(prefix + "/visualizations").json() == snapshots["visualizations"],
            )
            if name == "ask_sales":
                questions(client, uid, tuple(spec["columns"]), rec)
                adversarial(client, app, uid, foreign, directory, rec)
                limits(client, app, uid, rec)
            else:
                answer = client.post(
                    prefix + "/ask", json={"question": "Summarize the dataset"}
                ).json()
                rec.check("ask_execution", name, "golden/summary", "success", answer.get("status"))
