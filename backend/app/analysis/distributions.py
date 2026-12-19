"""Skewness descriptors, never claims of statistical normality."""

from backend.app.analysis.models import EDAOptions, Shape
from backend.app.profiling.models import NumericStatistics


def distribution(stats: NumericStatistics, options: EDAOptions) -> tuple[Shape, str]:
    if stats.unrepresentable_count:
        return Shape.UNAVAILABLE, "Some native values exceed analytical float representation."
    if stats.finite_count < 2:
        return (
            Shape.INSUFFICIENT,
            "At least two finite observations are needed for shape description.",
        )
    if stats.min == stats.max:
        return Shape.CONSTANT, "All observed finite values are equal."
    if stats.skewness is None:
        return Shape.INSUFFICIENT, "Skewness is unavailable for this sample."
    basis = "Skewness heuristic only; no normality test was performed."
    if abs(stats.skewness) < options.symmetric_skewness_threshold:
        return Shape.SYMMETRIC, basis
    return (Shape.RIGHT if stats.skewness > 0 else Shape.LEFT), basis
