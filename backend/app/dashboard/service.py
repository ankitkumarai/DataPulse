"""Validate references against the existing visualization service, never new analytics."""

from uuid import UUID

from backend.app.dashboard.errors import DashboardError
from backend.app.dashboard.models import (
    Dashboard,
    DashboardCollection,
    DashboardCreate,
    DashboardUpdate,
)
from backend.app.dashboard.repository import DashboardRepository
from backend.app.ingestion.service import DatasetService
from backend.app.visualization.models import ChartType
from backend.app.visualization.service import VisualizationService


class DashboardService:
    def __init__(
        self,
        datasets: DatasetService,
        visualizations: VisualizationService,
        repository: DashboardRepository,
    ) -> None:
        self._datasets = datasets
        self._visualizations = visualizations
        self._repository = repository

    def _validate(self, dataset_id: UUID, config: DashboardCreate) -> None:
        self._datasets.get(dataset_id)
        if not config.widgets:
            return
        # One existing Phase 7 generation per nonempty save. Reads only return configuration.
        report = self._visualizations.generate(dataset_id)
        if report.dataset_id != dataset_id or report.source != "original":
            raise DashboardError("chart_scope", "Charts are unavailable for this dataset.", 409)
        available = {chart.chart_id for chart in report.charts if chart.chart_type in ChartType}
        if any(widget.chart_id not in available for widget in config.widgets):
            # Foreign and unknown opaque IDs are indistinguishable; never search other datasets.
            raise DashboardError("chart_not_found", "A chart is unavailable in this dataset.", 404)

    def create(self, dataset_id: UUID, config: DashboardCreate) -> Dashboard:
        self._validate(dataset_id, config)
        return self._repository.create(dataset_id, config)

    def get(self, dataset_id: UUID, dashboard_id: UUID) -> Dashboard:
        self._datasets.get(dataset_id)
        return self._repository.get(dataset_id, dashboard_id)

    def list(self, dataset_id: UUID) -> DashboardCollection:
        self._datasets.get(dataset_id)
        return DashboardCollection(
            dataset_id=dataset_id, dashboards=self._repository.list(dataset_id)
        )

    def update(self, dataset_id: UUID, dashboard_id: UUID, config: DashboardUpdate) -> Dashboard:
        self.get(dataset_id, dashboard_id)
        self._validate(dataset_id, config)
        return self._repository.update(dataset_id, dashboard_id, config, config.version)

    def delete(self, dataset_id: UUID, dashboard_id: UUID) -> None:
        self._datasets.get(dataset_id)
        self._repository.delete(dataset_id, dashboard_id)
