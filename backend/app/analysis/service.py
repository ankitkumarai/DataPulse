"""Explicit DataFrame/cleaned-output entrypoints; original-only HTTP fallback."""

from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource, EDAOptions, EDAReport
from backend.app.cleaning.models import CleaningOutput
from backend.app.ingestion.service import DatasetService


class EDAService:
    def __init__(self, datasets: DatasetService, options: EDAOptions | None = None) -> None:
        self._datasets = datasets
        self._engine = EDAEngine(options)

    def analyze(self, dataset_id: UUID) -> EDAReport:
        return self._engine.analyze(
            self._datasets.load_dataframe(dataset_id),
            dataset_id=dataset_id,
            source=DataSource.ORIGINAL,
        )

    def analyze_frame(self, frame: pd.DataFrame, *, dataset_id: UUID | None = None) -> EDAReport:
        return self._engine.analyze(frame, dataset_id=dataset_id)

    def analyze_cleaned(self, output: CleaningOutput) -> EDAReport:
        return self._engine.analyze(
            output.cleaned_dataframe,
            dataset_id=output.metadata.dataset_id,
            source=DataSource.CLEANED,
        )
