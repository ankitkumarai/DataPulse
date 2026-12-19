"""Internal cleaned DataFrames are separate, transient, and never persisted here."""

from uuid import UUID

from backend.app.cleaning.models import CleaningOutput, CleaningPlan
from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.ingestion.service import DatasetService


class CleaningService:
    def __init__(self, datasets: DatasetService) -> None:
        self._datasets = datasets
        self._pipeline = CleaningPipeline()

    def clean(self, dataset_id: UUID, plan: CleaningPlan) -> CleaningOutput:
        dataframe = self._datasets.load_dataframe(dataset_id)
        return self._pipeline.run(dataframe, plan, dataset_id=dataset_id)
