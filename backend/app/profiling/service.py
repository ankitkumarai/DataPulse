"""Profile orchestration through the existing ingestion interface."""

from uuid import UUID

from backend.app.ingestion.service import DatasetService
from backend.app.profiling.models import DatasetProfile, ProfileOptions
from backend.app.profiling.profiler import DatasetProfiler


class ProfilingService:
    def __init__(self, datasets: DatasetService, options: ProfileOptions | None = None) -> None:
        self._datasets = datasets
        self._profiler = DatasetProfiler(options)

    def profile(self, dataset_id: UUID) -> DatasetProfile:
        metadata = self._datasets.get(dataset_id)
        dataframe = self._datasets.load_dataframe(dataset_id)
        return self._profiler.profile(
            dataframe, dataset_id=dataset_id, original_filename=metadata.original_filename
        )
