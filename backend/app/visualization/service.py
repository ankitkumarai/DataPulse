"""Deterministic bounded orchestration and explicit cleaned-output integration."""

import json
from hashlib import sha256
from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource, EDAOptions, EDAReport
from backend.app.cleaning.models import CleaningOutput
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.models import DatasetProfile
from backend.app.visualization.artifacts import VisualizationArtifacts
from backend.app.visualization.charts import render
from backend.app.visualization.errors import ChartUnavailable, VisualizationError
from backend.app.visualization.intelligence import collect
from backend.app.visualization.interpretation import plotting_projection
from backend.app.visualization.models import (
    ChartSpec,
    ChartType,
    OmittedChart,
    VisualizationOptions,
    VisualizationReport,
)


class VisualizationEngine:
    def __init__(self, options: VisualizationOptions | None = None) -> None:
        self.options = options or VisualizationOptions()

    def generate(self, frame: pd.DataFrame, eda: EDAReport) -> VisualizationReport:
        reported_columns = [name for names in eda.feature_types.values() for name in names]
        if frame.shape != (eda.row_count, eda.column_count) or set(frame.columns) != set(
            reported_columns
        ):
            raise VisualizationError()
        if not frame.columns.is_unique or any(not isinstance(n, str) for n in frame.columns):
            raise VisualizationError()
        frame, eda, interpreted = plotting_projection(frame, eda, self.options)
        charts: list[ChartSpec] = []
        omissions: list[OmittedChart] = []
        omitted_count = 0
        family_counts: dict[str, int] = {}
        type_counts: dict[ChartType, int] = {}
        limits = {
            "numeric": self.options.max_numeric_distribution_charts,
            "bar": self.options.max_categorical_charts,
            "scatter": self.options.max_scatter_charts,
            "line": self.options.max_datetime_charts,
            "missingness_bar": 1,
            "composition": self.options.intelligence.max_composition_charts,
            "aggregate": self.options.intelligence.max_aggregate_charts,
            "area": self.options.intelligence.max_area_charts,
            "correlation_heatmap": 1,
        }
        selected = collect(frame, eda, self.options)
        for candidate in selected:
            kind = candidate.kind
            family = "numeric" if kind in {ChartType.HISTOGRAM, ChartType.BOX} else str(kind)
            if kind in {ChartType.PIE, ChartType.DONUT}:
                family = "composition"
            elif kind == ChartType.BAR and candidate.aggregation:
                family = "aggregate"
            reason = candidate.omission
            if reason is None and len(charts) >= self.options.max_total_charts:
                reason = "chart_limit_reached"
            if reason is None and family_counts.get(family, 0) >= limits.get(family, 0):
                reason = "chart_family_limit_reached"
            if (
                reason is None
                and kind == ChartType.BAR
                and type_counts.get(kind, 0) >= self.options.max_categorical_charts
            ):
                reason = "chart_family_limit_reached"
            if (
                reason is None
                and kind == ChartType.BOX
                and type_counts.get(kind, 0) >= self.options.intelligence.max_box_charts
            ):
                reason = "chart_family_limit_reached"
            rendered = None
            if reason is None:
                try:
                    rendered = render(candidate, frame, eda, self.options)
                except ChartUnavailable as exc:
                    reason = exc.reason
                except (TypeError, ValueError, OverflowError) as exc:
                    raise VisualizationError() from exc
            if reason is not None:
                omitted_count += 1
                if len(omissions) < self.options.max_omitted_charts:
                    omissions.append(
                        OmittedChart(chart_type=kind, data_columns=candidate.columns, reason=reason)
                    )
                continue
            assert rendered is not None and kind is not None
            identity = json.dumps(
                [str(eda.dataset_id), eda.source.value, kind.value, candidate.columns]
                + ([candidate.aggregation] if candidate.aggregation else []),
                ensure_ascii=False,
            )
            charts.append(
                ChartSpec(
                    chart_id=f"{kind.value}:{sha256(identity.encode()).hexdigest()}",
                    chart_type=kind,
                    title=rendered.title,
                    description=candidate.reason,
                    reason=candidate.reason,
                    priority=candidate.priority,
                    intent=candidate.intent,
                    selection_score=candidate.score,
                    selection_reason=(
                        "Selected by evidence score, intent coverage, and configured family limits."
                    ),
                    x_column=candidate.columns[0]
                    if kind not in {ChartType.MISSINGNESS, ChartType.BOX}
                    else None,
                    y_column=candidate.columns[1]
                    if len(candidate.columns) == 2
                    and kind in {ChartType.SCATTER, ChartType.LINE, ChartType.BAR}
                    else candidate.columns[0]
                    if kind == ChartType.BOX
                    else None,
                    aggregation=rendered.aggregation,
                    data_columns=candidate.columns,
                    evidence={
                        **candidate.evidence,
                        **rendered.evidence,
                        "plotting_text_projection": [
                            n for n in candidate.columns if n in interpreted
                        ],
                    },
                    warnings=rendered.warnings
                    + (
                        (
                            "Strict numeric or ISO date text was interpreted for plotting; "
                            "stored values and original profile/quality types remain unchanged.",
                        )
                        if any(n in interpreted for n in candidate.columns)
                        else ()
                    ),
                    sampling=rendered.sampling,
                    plotly_spec=rendered.spec,
                )
            )
            family_counts[family] = family_counts.get(family, 0) + 1
            type_counts[kind] = type_counts.get(kind, 0) + 1
        return VisualizationReport(
            dataset_id=eda.dataset_id,
            source=eda.source,
            row_count=eda.row_count,
            column_count=eda.column_count,
            charts=tuple(charts),
            generated_chart_count=len(charts),
            retained_candidate_count=sum(
                c.omission is None and c.kind is not None for c in selected
            ),
            omitted_charts=tuple(omissions),
            omitted_chart_count=omitted_count,
            omitted_details_truncated=omitted_count - len(omissions),
            configuration=self.options,
            summary=f"Generated {len(charts)} bounded charts from {eda.source.value} data; "
            f"{omitted_count} considered chart items omitted. "
            "Source data is unchanged; analytical intent and plotting interpretations "
            "are disclosed per chart.",
        )


class VisualizationService:
    def __init__(
        self, datasets: DatasetService, options: VisualizationOptions | None = None
    ) -> None:
        self._datasets = datasets
        self.artifacts = VisualizationArtifacts()
        self._engine = VisualizationEngine(options)
        self._eda = EDAEngine(
            EDAOptions(
                top_n_categories=self._engine.options.top_n_categories,
                strong_correlation_threshold=self._engine.options.strong_correlation_threshold,
            )
        )

    def generate(self, dataset_id: UUID) -> VisualizationReport:
        frame = self._datasets.load_dataframe(dataset_id)
        report = self._engine.generate(
            frame, self._eda.analyze(frame, dataset_id=dataset_id, source=DataSource.ORIGINAL)
        )
        self.artifacts.remember(report)
        return report

    def generate_frame(
        self, frame: pd.DataFrame, *, dataset_id: UUID | None = None, eda: EDAReport | None = None
    ) -> VisualizationReport:
        if eda is not None and eda.dataset_id != dataset_id:
            raise VisualizationError()
        return self._engine.generate(frame, eda or self._eda.analyze(frame, dataset_id=dataset_id))

    def generate_profiled_original(
        self, frame: pd.DataFrame, profile: DatasetProfile
    ) -> VisualizationReport:
        """Reuse a scoped original profile while retaining this service's EDA configuration."""
        eda, _ = self._eda.analyze_with_profile(
            frame, dataset_id=profile.dataset_id, source=DataSource.ORIGINAL, profile=profile
        )
        return self._engine.generate(frame, eda)

    def generate_cleaned(
        self, output: CleaningOutput, *, eda: EDAReport | None = None
    ) -> VisualizationReport:
        if eda is not None and (
            eda.dataset_id != output.metadata.dataset_id or eda.source != DataSource.CLEANED
        ):
            raise VisualizationError()
        return self._engine.generate(
            output.cleaned_dataframe,
            eda
            or self._eda.analyze(
                output.cleaned_dataframe,
                dataset_id=output.metadata.dataset_id,
                source=DataSource.CLEANED,
            ),
        )
