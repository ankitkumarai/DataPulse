"""Stable identities and grounded, column-name-independent narrative templates."""

import json
from hashlib import sha256

from backend.app.analysis.models import EDAReport
from backend.app.insights.evidence import Fact
from backend.app.insights.models import Insight, InsightType
from backend.app.visualization.models import VisualizationReport


def candidate(fact: Fact, eda: EDAReport, charts: VisualizationReport | None) -> Insight:
    evidence = fact.evidence
    value = evidence["value"]
    kind = fact.kind
    caveat = "Only the supplied descriptive evidence is established."
    if kind == InsightType.MISSINGNESS:
        summary = (
            f"The column has {value}% missing values ({evidence['missing_count']} observations)."
        )
        caveat = "Analyses requiring complete observations may be affected. The cause is unknown."
    elif kind == InsightType.DISTRIBUTION:
        summary = f"The observed distribution is classified as {value}."
        caveat = "This EDA descriptor does not establish normality or statistical significance."
    elif kind == InsightType.OUTLIER:
        summary = f"There are {value} finite observations beyond the IQR-based bounds."
        caveat = "These observations may be legitimate; they are not confirmed errors."
    elif kind == InsightType.CORRELATION:
        summary = f"The columns have a strong Pearson correlation (r = {value})."
        caveat = "This describes association and does not establish causation."
    elif kind == InsightType.CATEGORICAL:
        summary = f"The largest category represents {value}% of non-null observations."
        caveat = "The observed concentration does not establish business meaning or its cause."
    elif kind == InsightType.TEMPORAL:
        summary = f"Native datetime observations cover {value} seconds."
        caveat = "Coverage alone does not establish a trend, seasonality, or future behavior."
    elif kind == InsightType.CARDINALITY:
        label = (
            "Identifier"
            if evidence["semantic_type"] == "identifier"
            else (
                "Potential identifier"
                if evidence["potential_identifier"]
                else "High-cardinality field"
            )
        )
        summary = f"{label}: {evidence['unique_count']} distinct non-null values ({value}%)."
        caveat = "This is the profiler's classification; cardinality alone is not a defect."
    else:
        summary = f"The existing {evidence['dimension']} quality score is {value}/100."
        caveat = "This is the Phase 3 heuristic score; unassessed properties remain unknown."
    identity = json.dumps(
        [
            str(eda.dataset_id),
            eda.source.value,
            kind.value,
            fact.columns,
            evidence.get("dimension"),
        ],
        ensure_ascii=False,
    )
    chart_types = {
        InsightType.MISSINGNESS: {"missingness_bar"},
        InsightType.DISTRIBUTION: {"histogram", "box"},
        InsightType.OUTLIER: {"box"},
        InsightType.CORRELATION: {"scatter"},
        InsightType.CATEGORICAL: {"bar"},
        InsightType.TEMPORAL: {"line"},
    }
    links = (
        tuple(
            sorted(
                c.chart_id
                for c in charts.charts
                if c.chart_type.value in chart_types.get(kind, set())
                and set(fact.columns).issubset(c.data_columns)
            )
        )
        if charts
        else ()
    )
    return Insight(
        insight_id=f"{kind.value}:{sha256(identity.encode()).hexdigest()}",
        insight_type=kind,
        severity=fact.severity,
        title=kind.value.replace("_", " ").capitalize(),
        summary=summary,
        detailed_explanation=summary + " " + caveat,
        columns=fact.columns,
        evidence=dict(evidence),
        source=fact.source,
        warnings=(caveat,),
        visualization_ids=links,
        evidence_strength="derived" if kind == InsightType.DISTRIBUTION else "direct",
    )


def narrative_choices(insight: Insight) -> dict[str, tuple[str, ...]]:
    """Closed language makes unsupported claims impossible, including paraphrased claims."""
    return {
        "title": (insight.title, "Observed " + insight.title.lower()),
        "summary": (insight.summary, "Observed evidence: " + insight.summary),
        "detailed_explanation": (
            insight.detailed_explanation,
            "Descriptive finding: " + insight.detailed_explanation,
        ),
    }
