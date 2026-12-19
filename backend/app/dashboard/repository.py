"""Replaceable process-local storage, matching the dataset registry lifetime."""

from datetime import UTC, datetime
from threading import RLock
from typing import Protocol
from uuid import UUID, uuid4

from backend.app.dashboard.errors import DashboardError, not_found
from backend.app.dashboard.models import MAX_DASHBOARDS, Dashboard, DashboardCreate


class DashboardRepository(Protocol):
    def create(self, dataset_id: UUID, config: DashboardCreate) -> Dashboard: ...
    def get(self, dataset_id: UUID, dashboard_id: UUID) -> Dashboard: ...
    def list(self, dataset_id: UUID) -> tuple[Dashboard, ...]: ...
    def update(
        self, dataset_id: UUID, dashboard_id: UUID, config: DashboardCreate, version: int
    ) -> Dashboard: ...
    def delete(self, dataset_id: UUID, dashboard_id: UUID) -> None: ...


class InMemoryDashboardRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[UUID, UUID], Dashboard] = {}
        self._lock = RLock()

    def create(self, dataset_id: UUID, config: DashboardCreate) -> Dashboard:
        with self._lock:
            if len(self.list(dataset_id)) >= MAX_DASHBOARDS:
                raise DashboardError("dashboard_limit", "Dashboard limit reached for this dataset.")
            now = datetime.now(UTC)
            item = Dashboard(
                **config.canonical().model_dump(),
                dashboard_id=uuid4(),
                dataset_id=dataset_id,
                version=1,
                created_at=now,
                updated_at=now,
            )
            self._items[(dataset_id, item.dashboard_id)] = item
            return item.model_copy(deep=True)

    def get(self, dataset_id: UUID, dashboard_id: UUID) -> Dashboard:
        with self._lock:
            item = self._items.get((dataset_id, dashboard_id))
            if item is None:
                raise not_found()
            return item.model_copy(deep=True)

    def list(self, dataset_id: UUID) -> tuple[Dashboard, ...]:
        with self._lock:
            return tuple(
                item.model_copy(deep=True)
                for item in sorted(
                    (value for (owner, _), value in self._items.items() if owner == dataset_id),
                    key=lambda d: (d.created_at, str(d.dashboard_id)),
                )
            )

    def update(
        self, dataset_id: UUID, dashboard_id: UUID, config: DashboardCreate, version: int
    ) -> Dashboard:
        with self._lock:
            previous = self.get(dataset_id, dashboard_id)
            if version != previous.version:
                raise DashboardError(
                    "dashboard_conflict", "Dashboard changed. Reopen it before saving again.", 409
                )
            item = Dashboard(
                **config.canonical().model_dump(),
                dashboard_id=dashboard_id,
                dataset_id=dataset_id,
                version=previous.version + 1,
                created_at=previous.created_at,
                updated_at=datetime.now(UTC),
            )
            self._items[(dataset_id, dashboard_id)] = item
            return item.model_copy(deep=True)

    def delete(self, dataset_id: UUID, dashboard_id: UUID) -> None:
        with self._lock:
            self.get(dataset_id, dashboard_id)
            del self._items[(dataset_id, dashboard_id)]
