"""Replaceable, process-local metadata registry; deliberately non-persistent."""

from threading import RLock
from typing import Protocol
from uuid import UUID

from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.models import StoredDataset


class DatasetRegistry(Protocol):
    def register(self, dataset: StoredDataset) -> None: ...
    def get(self, dataset_id: UUID) -> StoredDataset: ...
    def list(self) -> list[StoredDataset]: ...
    def delete(self, dataset_id: UUID) -> None: ...


class InMemoryDatasetRegistry:
    def __init__(self) -> None:
        self._datasets: dict[UUID, StoredDataset] = {}
        self._lock = RLock()

    def register(self, dataset: StoredDataset) -> None:
        with self._lock:
            if dataset.dataset_id in self._datasets:
                raise IngestionError("dataset_conflict", "Dataset ID already registered.", 409)
            self._datasets[dataset.dataset_id] = dataset

    def get(self, dataset_id: UUID) -> StoredDataset:
        with self._lock:
            try:
                return self._datasets[dataset_id]
            except KeyError as exc:
                raise IngestionError("dataset_not_found", "Dataset not found.", 404) from exc

    def list(self) -> list[StoredDataset]:
        with self._lock:
            return list(self._datasets.values())

    def delete(self, dataset_id: UUID) -> None:
        with self._lock:
            self.get(dataset_id)
            del self._datasets[dataset_id]
