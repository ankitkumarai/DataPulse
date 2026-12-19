"""Moderate-load resource bounds; timings are observations, not machine-specific gates."""

import time

import pandas as pd
import pytest

from backend.app.analysis.analysis import EDAEngine
from backend.app.visualization.models import ChartType, VisualizationOptions
from backend.app.visualization.service import VisualizationEngine


@pytest.mark.parametrize("case", ["numeric", "categorical", "many_columns", "scatter"])
def test_bounded_moderate_load(case: str) -> None:
    if case == "numeric":
        frame = pd.DataFrame(
            {f"measure_{i}": [float(j + i) for j in range(20000)] for i in range(4)}
        )
    elif case == "categorical":
        frame = pd.DataFrame(
            {f"region_{i}": [f"group{j % 8}" for j in range(20000)] for i in range(4)}
        )
    elif case == "many_columns":
        frame = pd.DataFrame(
            {f"measure_{i}": [float(j + i) for j in range(500)] for i in range(110)}
        )
    else:
        frame = pd.DataFrame(
            {"a": [float(i) for i in range(30000)], "b": [float(2 * i) for i in range(30000)]}
        )
    eda = EDAEngine().analyze(frame)
    started = time.perf_counter()
    report = VisualizationEngine(
        VisualizationOptions(max_total_charts=12, max_scatter_points=250)
    ).generate(frame, eda)
    elapsed = time.perf_counter() - started
    assert report.generated_chart_count <= 12
    assert len(report.omitted_charts) <= 100
    assert len(report.model_dump_json().encode()) < 500000
    for chart in report.charts:
        if chart.chart_type == ChartType.SCATTER:
            assert chart.sampling.sample_size <= 250
        if chart.chart_type == ChartType.HISTOGRAM:
            assert isinstance(chart.evidence["bin_count"], int)
            assert chart.evidence["bin_count"] <= 50
    print(
        f"{case}: {len(frame)} rows x {len(frame.columns)} columns; "
        f"{report.generated_chart_count} charts; {len(report.model_dump_json().encode())} bytes; "
        f"visualization={elapsed:.3f}s (EDA excluded)"
    )
