"""Ground truth from elementary Python/statistics, never production helpers."""

import math
import statistics
from collections import Counter
from typing import Any


def quantile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(values) - 1) * fraction
    lower = math.floor(index)
    return ordered[lower] + (ordered[math.ceil(index)] - ordered[lower]) * (index - lower)


def numbers(values: list[Any]) -> dict[str, Any]:
    observed = [float(v) for v in values if v is not None]
    finite = [v for v in observed if math.isfinite(v)]
    n = len(finite)
    mean = sum(finite) / n if n else None
    std = statistics.stdev(finite) if n > 1 else None
    skew = None
    if n >= 3 and std and mean is not None:
        skew = n * sum(((v - mean) / std) ** 3 for v in finite) / ((n - 1) * (n - 2))
    q1, q3 = quantile(finite, 0.25), quantile(finite, 0.75)
    return dict(
        count=len(observed),
        finite_count=n,
        mean=mean,
        median=statistics.median(finite) if n else None,
        std=std,
        min=min(finite) if n else None,
        max=max(finite) if n else None,
        q1=q1,
        q3=q3,
        iqr=q3 - q1 if q3 is not None and q1 is not None else None,
        skewness=skew,
    )


def pearson(left: list[Any], right: list[Any]) -> float | None:
    pairs = [
        (float(a), float(b))
        for a, b in zip(left, right, strict=True)
        if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
    ]
    if len(pairs) < 3:
        return None
    x, y = zip(*pairs, strict=True)
    mx, my = sum(x) / len(x), sum(y) / len(y)
    denominator = math.sqrt(sum((v - mx) ** 2 for v in x) * sum((v - my) ** 2 for v in y))
    return sum((a - mx) * (b - my) for a, b in pairs) / denominator if denominator else None


def classification(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    labels = sorted({label for pair in pairs for label in pair})
    output: dict[str, Any] = {}
    for label in labels:
        tp = sum(a == label and b == label for a, b in pairs)
        predicted = sum(b == label for _, b in pairs)
        support = sum(a == label for a, _ in pairs)
        precision = tp / predicted if predicted else 0
        recall = tp / support if support else 0
        output[label] = dict(
            precision=precision,
            recall=recall,
            support=support,
            f1=2 * precision * recall / (precision + recall) if precision + recall else 0,
        )
    return {
        "accuracy": sum(a == b for a, b in pairs) / len(pairs) if pairs else None,
        "labels": output,
    }


def categories(values: list[Any], top: int = 10) -> list[tuple[str, int]]:
    counts = Counter(str(v) for v in values if v is not None)
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:top]
