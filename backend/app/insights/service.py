"""Load/profile/analyze once. No chart generation, persistence, or data mutation."""

from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource, EDAOptions, EDAReport
from backend.app.cleaning.models import CleaningOutput
from backend.app.ingestion.service import DatasetService
from backend.app.insights.generator import InsightEngine
from backend.app.insights.models import InsightOptions, InsightReport
from backend.app.insights.narrative import InsightNarrativeProvider, overlay
from backend.app.profiling.models import DatasetProfile
from backend.app.quality.engine import QualityEngine
from backend.app.quality.models import DatasetQualityReport
from backend.app.visualization.models import VisualizationReport


class InsightService:
    def __init__(
        self,
        datasets: DatasetService,
        options: InsightOptions | None = None,
        provider: InsightNarrativeProvider | None = None,
        eda_options: EDAOptions | None = None,
    ) -> None:
        self._datasets = datasets
        self._eda = EDAEngine(eda_options)
        self._engine = InsightEngine(options)
        self.provider = provider

    async def generate(self, dataset_id: UUID) -> InsightReport:
        return await self.generate_frame(
            self._datasets.load_dataframe(dataset_id),
            dataset_id=dataset_id,
            source=DataSource.ORIGINAL,
        )

    async def generate_frame(
        self,
        frame: pd.DataFrame,
        *,
        dataset_id: UUID | None = None,
        source: DataSource = DataSource.SUPPLIED,
        charts: VisualizationReport | None = None,
    ) -> InsightReport:
        eda, profile = self._eda.analyze_with_profile(frame, dataset_id=dataset_id, source=source)
        return await self.generate_reports(eda, profile, QualityEngine().evaluate(profile), charts)

    async def generate_cleaned(
        self, output: CleaningOutput, *, charts: VisualizationReport | None = None
    ) -> InsightReport:
        return await self.generate_frame(
            output.cleaned_dataframe,
            dataset_id=output.metadata.dataset_id,
            source=DataSource.CLEANED,
            charts=charts,
        )

    async def generate_reports(
        self,
        eda: EDAReport,
        profile: DatasetProfile,
        quality: DatasetQualityReport,
        charts: VisualizationReport | None = None,
    ) -> InsightReport:
        """Reuse a caller-owned snapshot, including actual existing charts if available."""
        return await overlay(self._engine.generate(eda, profile, quality, charts), self.provider)
