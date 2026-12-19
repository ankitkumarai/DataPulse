"""Pure report generation from already-computed snapshots."""

from collections import Counter

from backend.app.analysis.models import EDAReport
from backend.app.insights.evidence import extract
from backend.app.insights.models import (
    GenerationMetadata,
    Insight,
    InsightOptions,
    InsightReport,
    InsightType,
)
from backend.app.insights.rules import candidate
from backend.app.insights.validator import validate
from backend.app.profiling.models import DatasetProfile
from backend.app.quality.models import DatasetQualityReport
from backend.app.visualization.models import VisualizationReport


class InsightEngine:
    def __init__(self, options: InsightOptions | None = None) -> None:
        self.options = options or InsightOptions()

    def generate(
        self,
        eda: EDAReport,
        profile: DatasetProfile,
        quality: DatasetQualityReport,
        charts: VisualizationReport | None = None,
    ) -> InsightReport:
        if charts is not None and (
            charts.dataset_id != eda.dataset_id
            or charts.source != eda.source
            or (charts.row_count, charts.column_count) != (eda.row_count, eda.column_count)
        ):
            raise ValueError("Visualization snapshot does not match EDA")
        facts = extract(eda, profile, quality)
        priority = {"important": 0, "warning": 1, "info": 2}
        facts.sort(
            key=lambda f: (
                priority[f.severity],
                f.kind.value,
                f.columns,
                str(f.evidence.get("dimension", "")),
            )
        )
        selected: list[Insight] = []
        counts: Counter[InsightType] = Counter()
        omitted: Counter[InsightType] = Counter()
        names = {c.column_name for c in profile.columns}
        for fact in facts:
            limit = getattr(
                self.options,
                "max_" + ("quality" if fact.kind == InsightType.QUALITY else fact.kind.value),
            )
            if len(selected) >= self.options.max_total or counts[fact.kind] >= limit:
                omitted[fact.kind] += 1
                continue
            insight = candidate(fact, eda, charts)
            validate(insight, candidate(fact, eda, charts), names)
            selected.append(insight)
            counts[fact.kind] += 1
        return InsightReport(
            dataset_id=eda.dataset_id,
            source=eda.source,
            row_count=eda.row_count,
            column_count=eda.column_count,
            insights=tuple(selected),
            summary=f"{len(selected)} evidence-grounded descriptive insights; no data was changed.",
            configuration=self.options,
            generation_metadata=GenerationMetadata(llm_status="disabled"),
            generated_insight_count=len(selected),
            omitted_insight_count=sum(omitted.values()),
            omitted_by_type=dict(sorted(omitted.items())),
        )
