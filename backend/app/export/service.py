"""Read-only resolution, validation, rendering and safe failure boundary."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import UUID

from pydantic import ValidationError

from backend.app.dashboard.models import Dashboard, DashboardWidget
from backend.app.dashboard.service import DashboardService
from backend.app.export.errors import ExportError
from backend.app.export.models import (
    DashboardExport,
    ExportFile,
    ExportOptions,
    FullReportExport,
    FullReportExportFile,
    VisualizationExport,
    VisualizationExportFile,
)
from backend.app.export.pdf import compose, plan
from backend.app.export.report_pdf import compose_full_report
from backend.app.export.validators import safe_filename, static_spec
from backend.app.ingestion.service import DatasetService
from backend.app.reports.service import ReportService
from backend.app.visualization.artifacts import VisualizationArtifacts

# Matplotlib's renderer/font machinery is process-global. Do not queue unbounded work.
_RENDER_LOCK = Lock()


@dataclass(frozen=True)
class _VisualizationPresentation:
    name: str
    description: str
    dataset_id: UUID
    version: int
    widgets: tuple[DashboardWidget, ...]


class DashboardExportService:
    def __init__(
        self,
        dashboards: DashboardService,
        datasets: DatasetService,
        artifacts: VisualizationArtifacts,
        reports: ReportService,
        options: ExportOptions | None = None,
    ) -> None:
        self._dashboards = dashboards
        self._datasets = datasets
        self._artifacts = artifacts
        self._reports = reports
        self.options = options or ExportOptions()

    def export(
        self,
        dataset_id: UUID,
        dashboard_id: UUID,
        expected_version: int | None = None,
        *,
        generated_at: datetime | None = None,
    ) -> ExportFile:
        # Scoped lookup precedes artifact resolution; no report/EDA/DataFrame service is called.
        saved = self._dashboards.get(dataset_id, dashboard_id)
        if expected_version is not None and saved.version != expected_version:
            raise ExportError(
                "export_version_conflict",
                "The saved dashboard changed. Reload it before exporting.",
                409,
            )
        if not _RENDER_LOCK.acquire(blocking=False):
            raise ExportError(
                "export_busy", "Another PDF is being generated. Please retry shortly.", 429
            )
        try:
            dashboard = Dashboard.model_validate(saved.model_dump())
            dataset_name = self._datasets.get(dataset_id).original_filename
            charts = {}
            if dashboard.widgets:
                report = self._artifacts.get(dataset_id)
                if report is None:
                    raise ExportError(
                        "export_artifacts_unavailable",
                        "Chart artifacts are unavailable. Open Visualizations, then retry export.",
                        409,
                    )
                if report.dataset_id != dataset_id or report.source != "original":
                    raise ExportError(
                        "export_chart_scope", "Chart artifacts do not match this dataset.", 409
                    )
                charts = {chart.chart_id: chart for chart in report.charts}
                if len(charts) != len(report.charts) or any(
                    w.chart_id not in charts for w in dashboard.widgets
                ):
                    raise ExportError(
                        "export_chart_missing",
                        "A saved chart is no longer available. "
                        "Review the dashboard before exporting.",
                    )
            selected = {w.chart_id: charts[w.chart_id] for w in dashboard.widgets}
            specs = {key: static_spec(chart) for key, chart in selected.items()}
            placements, page_count = plan(dashboard, selected, specs, dataset_name, self.options)
            timestamp = generated_at or datetime.now(UTC)
            content = compose(
                dashboard,
                dataset_name,
                timestamp,
                placements,
                page_count,
                specs,
                self.options,
                monotonic() + self.options.max_seconds,
            )
            return ExportFile(
                DashboardExport(
                    dashboard_id=dashboard_id,
                    dataset_id=dataset_id,
                    dashboard_name=dashboard.name,
                    dashboard_version=dashboard.version,
                    generated_at=timestamp,
                    page_count=page_count,
                    widget_count=len(dashboard.widgets),
                ),
                safe_filename(dashboard.name),
                content,
            )
        except ExportError:
            raise
        except (
            ValidationError,
            ValueError,
            TypeError,
            OverflowError,
            RuntimeError,
            OSError,
        ) as exc:
            raise ExportError() from exc
        finally:
            _RENDER_LOCK.release()

    def export_visualizations(
        self,
        dataset_id: UUID,
        *,
        generated_at: datetime | None = None,
    ) -> VisualizationExportFile:
        dataset = self._datasets.get(dataset_id)
        report = self._artifacts.get(dataset_id)
        if report is None:
            raise ExportError(
                "export_artifacts_unavailable",
                "Chart artifacts are unavailable. Open Visualizations, then retry export.",
                409,
            )
        if report.dataset_id != dataset_id or report.source != "original":
            raise ExportError(
                "export_chart_scope", "Chart artifacts do not match this dataset.", 409
            )
        if not _RENDER_LOCK.acquire(blocking=False):
            raise ExportError(
                "export_busy", "Another PDF is being generated. Please retry shortly.", 429
            )
        try:
            charts = {chart.chart_id: chart for chart in report.charts}
            if len(charts) != len(report.charts):
                raise ExportError("export_chart_missing", "A generated chart is unavailable.")
            widgets = tuple(
                DashboardWidget(
                    widget_id=f"visual-{index}",
                    chart_id=chart.chart_id,
                    x=(index % 2) * 6,
                    y=index // 2,
                    width=6,
                    height=5,
                )
                for index, chart in enumerate(report.charts)
            )
            presentation = _VisualizationPresentation(
                name="Generated visualizations",
                description=report.summary,
                dataset_id=dataset_id,
                version=1,
                widgets=widgets,
            )
            specs = {key: static_spec(chart) for key, chart in charts.items()}
            placements, page_count = plan(
                presentation, charts, specs, dataset.original_filename, self.options
            )
            timestamp = generated_at or datetime.now(UTC)
            content = compose(
                presentation,
                dataset.original_filename,
                timestamp,
                placements,
                page_count,
                specs,
                self.options,
                monotonic() + self.options.max_seconds,
                "visualizations",
            )
            name = f"{Path(dataset.original_filename).stem}-visualizations"
            return VisualizationExportFile(
                VisualizationExport(
                    dataset_id=dataset_id,
                    generated_at=timestamp,
                    page_count=page_count,
                    chart_count=len(report.charts),
                ),
                safe_filename(name),
                content,
            )
        except ExportError:
            raise
        except (
            ValidationError,
            ValueError,
            TypeError,
            OverflowError,
            RuntimeError,
            OSError,
        ) as exc:
            raise ExportError() from exc
        finally:
            _RENDER_LOCK.release()

    async def export_report(
        self,
        dataset_id: UUID,
        *,
        generated_at: datetime | None = None,
    ) -> FullReportExportFile:
        dataset = self._datasets.get(dataset_id)
        report = await self._reports.generate(dataset_id)
        if report.dataset_id != dataset_id:
            raise ExportError("export_report_scope", "Report does not match this dataset.", 409)
        if not _RENDER_LOCK.acquire(blocking=False):
            raise ExportError(
                "export_busy", "Another PDF is being generated. Please retry shortly.", 429
            )
        try:
            timestamp = generated_at or datetime.now(UTC)
            content, page_count = compose_full_report(
                report, dataset.original_filename, timestamp, self.options
            )
            name = f"{Path(dataset.original_filename).stem}-full-report"
            return FullReportExportFile(
                FullReportExport(
                    dataset_id=dataset_id,
                    report_id=report.report_id,
                    generated_at=timestamp,
                    page_count=page_count,
                ),
                safe_filename(name),
                content,
            )
        except ExportError:
            raise
        except (
            ValidationError,
            ValueError,
            TypeError,
            OverflowError,
            RuntimeError,
            OSError,
        ) as exc:
            raise ExportError() from exc
        finally:
            _RENDER_LOCK.release()
