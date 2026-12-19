"""Bounded process-local copies of completed artifacts; never generates analysis."""

from collections import OrderedDict
from threading import RLock
from uuid import UUID

from backend.app.visualization.models import VisualizationReport


class VisualizationArtifacts:
    def __init__(self, max_bytes: int = 64 * 1024 * 1024, max_entries: int = 32) -> None:
        if max_bytes < 1 or max_entries < 1:
            raise ValueError("Artifact cache limits must be positive")
        self._max_bytes = max_bytes
        self._max_entries = max_entries
        self._size = 0
        self._reports: OrderedDict[UUID, bytes] = OrderedDict()
        self._lock = RLock()

    def remember(self, report: VisualizationReport) -> None:
        if report.dataset_id is None or report.source != "original":
            return
        encoded = report.model_dump_json().encode("utf-8")
        with self._lock:
            previous = self._reports.pop(report.dataset_id, None)
            self._size -= len(previous) if previous else 0
            # Oversized results remain valid for the existing visualization API, but not cached.
            if len(encoded) > min(self._max_bytes, 8 * 1024 * 1024):
                return
            while self._reports and (
                self._size + len(encoded) > self._max_bytes
                or len(self._reports) >= self._max_entries
            ):
                _, evicted = self._reports.popitem(last=False)
                self._size -= len(evicted)
            self._reports[report.dataset_id] = encoded
            self._size += len(encoded)

    def get(self, dataset_id: UUID) -> VisualizationReport | None:
        with self._lock:
            encoded = self._reports.get(dataset_id)
            if encoded is None:
                return None
            self._reports.move_to_end(dataset_id)
        return VisualizationReport.model_validate_json(encoded)
