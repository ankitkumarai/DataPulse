"""Transparent screening scores; these weights are engineering heuristics."""

from collections.abc import Mapping
from math import fsum

from backend.app.quality.models import (
    Dimension,
    DimensionEvidence,
    DimensionScore,
    QualityIssue,
    ScoreStatus,
)

SCORE_PRECISION = 2
DIMENSION_WEIGHTS: Mapping[Dimension, float] = {
    Dimension.COMPLETENESS: 0.30,
    Dimension.UNIQUENESS: 0.20,
    Dimension.VALIDITY: 0.20,
    Dimension.CONSISTENCY: 0.15,
    Dimension.OUTLIER_HEALTH: 0.15,
}
STATUS_THRESHOLDS = (
    (90, ScoreStatus.EXCELLENT),
    (75, ScoreStatus.GOOD),
    (60, ScoreStatus.NEEDS_ATTENTION),
    (40, ScoreStatus.POOR),
    (0, ScoreStatus.CRITICAL),
)
SCORE_FORMULA = "round(100 * (1 - affected_count / evaluated_count), 2)"
OVERALL_FORMULA = "round(sum(dimension.score * dimension.effective_weight), 2)"


def score_status(score: float | None) -> ScoreStatus:
    if score is None:
        return ScoreStatus.NOT_ASSESSED
    for threshold, status in STATUS_THRESHOLDS:
        if score >= threshold:
            return status
    return ScoreStatus.CRITICAL


def score_dimensions(
    evidence: Mapping[Dimension, DimensionEvidence], issues: tuple[QualityIssue, ...]
) -> tuple[DimensionScore, ...]:
    available_weight = fsum(
        DIMENSION_WEIGHTS[dimension]
        for dimension in Dimension
        if evidence[dimension].evaluated_count > 0
    )
    result: list[DimensionScore] = []
    for dimension in Dimension:
        item = evidence[dimension]
        if item.affected_count > item.evaluated_count:
            raise ValueError("Affected quality count cannot exceed the evaluated count.")
        score = (
            round(100 * (1 - item.affected_count / item.evaluated_count), SCORE_PRECISION)
            if item.evaluated_count
            else None
        )
        result.append(
            DimensionScore(
                dimension=dimension,
                score=score,
                status=score_status(score),
                weight=DIMENSION_WEIGHTS[dimension],
                effective_weight=DIMENSION_WEIGHTS[dimension] / available_weight
                if score is not None
                else 0,
                formula=SCORE_FORMULA,
                explanation=item.explanation
                + (" No eligible evidence; this dimension is not scored." if score is None else ""),
                indicators={
                    **item.indicators,
                    "affected_count": item.affected_count,
                    "evaluated_count": item.evaluated_count,
                },
                issue_count=sum(issue.dimension == dimension for issue in issues),
            )
        )
    return tuple(result)


def overall_score(dimensions: tuple[DimensionScore, ...]) -> float | None:
    scored = [item for item in dimensions if item.score is not None]
    if not scored:
        return None
    return round(
        fsum(item.score * item.effective_weight for item in scored if item.score is not None),
        SCORE_PRECISION,
    )
