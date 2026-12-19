"""Bounded pairwise finite Pearson associations, with explicit sample counts."""

import math

import numpy as np
import pandas as pd

from backend.app.analysis.models import CorrelationPair, Correlations, EDAOptions, Exclusion


def correlations(
    arrays: dict[str, pd.Series], exclusions: list[Exclusion], options: EDAOptions
) -> Correlations:
    names = sorted(arrays)
    selected = names[: options.max_correlation_columns]
    excluded = [
        *exclusions,
        *(
            Exclusion(column_name=name, reason="correlation_column_limit")
            for name in names[len(selected) :]
        ),
    ]
    size = len(selected)
    matrix: list[list[float | None]] = [[None] * size for _ in range(size)]
    counts = [[0] * size for _ in range(size)]
    pairs: list[CorrelationPair] = []
    for i, name in enumerate(selected):
        for j in range(i, size):
            left, right = arrays[name], arrays[selected[j]]
            mask = left.notna() & right.notna()
            count = int(mask.sum())
            counts[i][j] = counts[j][i] = count
            if count < options.minimum_correlation_pairs:
                continue
            a, b = left[mask].to_numpy(), right[mask].to_numpy()
            # Scale before centering and normalize before dot products to avoid overflow.
            a = a / (float(np.max(np.abs(a))) or 1.0)
            b = b / (float(np.max(np.abs(b))) or 1.0)
            a, b = a - a.mean(), b - b.mean()
            norm_a, norm_b = float(np.linalg.norm(a)), float(np.linalg.norm(b))
            if not norm_a or not norm_b:
                continue
            value = float(np.dot(a / norm_a, b / norm_b))
            if not math.isfinite(value):
                continue
            value = max(-1.0, min(1.0, value))
            matrix[i][j] = matrix[j][i] = value
            if i != j and abs(value) >= options.strong_correlation_threshold:
                pairs.append(
                    CorrelationPair(
                        column_a=name, column_b=selected[j], correlation=value, pair_count=count
                    )
                )
    return Correlations(
        columns=tuple(selected),
        matrix=tuple(tuple(row) for row in matrix),
        pair_counts=tuple(tuple(row) for row in counts),
        strong_pairs=tuple(
            sorted(pairs, key=lambda p: (-abs(p.correlation), p.column_a, p.column_b))
        ),
        excluded_columns=tuple(sorted(excluded, key=lambda e: e.column_name)),
        minimum_pairs=options.minimum_correlation_pairs,
    )
