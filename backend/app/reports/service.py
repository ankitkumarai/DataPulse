"""Lazy artifact orchestration for the current non-persistent application."""

from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource, EDAOptions
from backend.app.cleaning.models import CleaningOutput, CleaningResult
from backend.app.decision.engine import CleaningDecisionEngine
from backend.app.ingestion.service import DatasetService
from backend.app.insights.service import InsightService
from backend.app.profiling.models import ProfileOptions
from backend.app.quality.engine import QualityEngine
from backend.app.reports.composer import ReportComposer
from backend.app.reports.errors import ReportError
from backend.app.reports.models import Report, ReportOptions
from backend.app.visualization.models import VisualizationOptions
from backend.app.visualization.service import VisualizationEngine


class ReportService:
    def __init__(
        self,
        datasets: DatasetService,
        insights: InsightService,
        *,
        profile_top_n: int = 5,
        visualization_options: VisualizationOptions | None = None,
        options: ReportOptions | None = None,
    ) -> None:
        self._datasets = datasets
        self._insights = insights
        self._visualizations = VisualizationEngine(visualization_options)
        self._profile_top_n = profile_top_n
        self._eda = EDAEngine(
            EDAOptions(
                top_n_categories=max(
                    10, profile_top_n, self._visualizations.options.top_n_categories
                )
            )
        )
        self.composer = ReportComposer(options)

    async def generate(self, dataset_id: UUID) -> Report:
        frame = self._datasets.load_dataframe(dataset_id)
        return await self.generate_frame(frame, dataset_id=dataset_id, source=DataSource.ORIGINAL)

    async def generate_cleaned(self, output: CleaningOutput) -> Report:
        if output.metadata.dataset_id is None:
            raise ReportError()
        return await self.generate_frame(
            output.cleaned_dataframe,
            dataset_id=output.metadata.dataset_id,
            source=DataSource.CLEANED,
            execution=output.metadata,
        )

    async def generate_frame(
        self,
        frame: pd.DataFrame,
        *,
        dataset_id: UUID,
        source: DataSource = DataSource.SUPPLIED,
        execution: CleaningResult | None = None,
    ) -> Report:
        # No persistent upstream artifact cache exists. Each engine is called once.
        eda, profile = self._eda.analyze_with_profile(frame, dataset_id=dataset_id, source=source)
        # Reuse the larger bounded category summary; preserve PROFILE_TOP_N for quality rules.
        # Slicing an existing summary does not rescan records or recalculate statistics.
        profile = profile.model_copy(
            update={
                "options": ProfileOptions(top_n=self._profile_top_n),
                "columns": tuple(
                    c.model_copy(
                        update={
                            "categorical_statistics": c.categorical_statistics.model_copy(
                                update={
                                    "top_categories": c.categorical_statistics.top_categories[
                                        : self._profile_top_n
                                    ]
                                }
                            )
                        }
                    )
                    if c.categorical_statistics is not None
                    else c
                    for c in profile.columns
                ),
            }
        )
        quality = QualityEngine().evaluate(profile)
        plan = CleaningDecisionEngine().evaluate(profile, quality)
        charts = self._visualizations.generate(frame, eda)
        insights = await self._insights.generate_reports(eda, profile, quality, charts)
        return self.composer.compose(
            profile,
            source=source,
            quality=quality,
            plan=plan,
            execution=execution,
            eda=eda,
            visualizations=charts,
            insights=insights,
        )
