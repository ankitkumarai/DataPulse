"""Create synthetic, ignored PDF review artifacts; never touch the normal data store."""

import os
import tempfile
from io import BytesIO
from pathlib import Path
from typing import cast

from backend.app.core.config import Settings
from backend.app.dashboard.models import DashboardCreate, DashboardWidget
from backend.app.dashboard.service import DashboardService
from backend.app.export.service import DashboardExportService
from backend.app.ingestion.service import DatasetService
from backend.app.visualization.models import ChartType
from backend.app.visualization.service import VisualizationService
from backend.tests.test_insights import rich_frame


def main() -> None:
    os.environ["DEBUG"] = "false"
    from backend.app.main import create_app

    root = Path(__file__).resolve().parents[1]
    output = root / "docs" / "export-previews"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pdf-review-", dir=root / ".pytest_cache") as temporary:
        app = create_app(Settings(data_dir=Path(temporary), insights_llm_enabled=False))
        datasets = cast(DatasetService, app.state.dataset_service)
        dashboards = cast(DashboardService, app.state.dashboard_service)
        exporter = cast(DashboardExportService, app.state.dashboard_export_service)
        visualizations = cast(VisualizationService, app.state.visualization_service)
        stream = BytesIO()
        rich_frame().to_excel(stream, index=False)
        stream.seek(0)
        dataset = datasets.ingest(stream, "sample-sales.xlsx")
        report = visualizations.generate(dataset.dataset_id)
        widgets = tuple(
            DashboardWidget(
                widget_id=f"widget-{index}",
                chart_id=chart.chart_id,
                x=(index % 2) * 6,
                y=(index // 2) * 4,
                width=6,
                height=4,
            )
            for index, chart in enumerate(report.charts)
        )
        for name, count in (
            ("empty", 0),
            ("one-chart", 1),
            ("two-charts", 2),
            ("multiple-rows", 4),
            ("multiple-pages", len(widgets)),
        ):
            saved = dashboards.create(
                dataset.dataset_id,
                DashboardCreate(
                    name=f"Sales overview · {name}",
                    description="Synthetic dashboard for static PDF review.",
                    widgets=widgets[:count],
                ),
            )
            result = exporter.export(dataset.dataset_id, saved.dashboard_id)
            (output / f"{name}.pdf").write_bytes(result.content)
            print(f"{name}: {result.metadata.page_count} pages, {len(result.content)} bytes")
        frame = rich_frame()
        frame["category"] = [
            "Enterprise customers & strategic partners in the northern region"
            if i < 10
            else "Independent businesses / specialist distributors in the south"
            for i in range(len(frame))
        ]
        long_stream = BytesIO()
        frame.to_excel(long_stream, index=False)
        long_stream.seek(0)
        long_dataset = datasets.ingest(long_stream, "long-category-labels.xlsx")
        long_report = visualizations.generate(long_dataset.dataset_id)
        chart = next(c for c in long_report.charts if c.chart_type == ChartType.BAR)
        saved = dashboards.create(
            long_dataset.dataset_id,
            DashboardCreate(
                name="Regional customer composition with long category labels",
                description=(
                    "Labels are preserved as literal text. "
                    "This is a static rendering of existing chart coordinates."
                ),
                widgets=(
                    DashboardWidget(
                        widget_id="long-labels",
                        chart_id=chart.chart_id,
                        x=0,
                        y=0,
                        width=12,
                        height=5,
                    ),
                ),
            ),
        )
        result = exporter.export(long_dataset.dataset_id, saved.dashboard_id)
        (output / "long-labels.pdf").write_bytes(result.content)
        print(f"long-labels: {result.metadata.page_count} pages, {len(result.content)} bytes")


if __name__ == "__main__":
    main()
