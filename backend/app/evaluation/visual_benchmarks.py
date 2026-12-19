"""Selection boundary checks, independent of aesthetics and pixel rendering."""

import math
from typing import Any
from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.evaluation.assertions import Recorder
from backend.app.visualization.models import VisualizationOptions
from backend.app.visualization.service import VisualizationEngine


def boundaries(rec: Recorder) -> None:
    for missing in (79, 80, 81):
        data = pd.DataFrame({"amount": [float(i) for i in range(100 - missing)] + [None] * missing})
        eda = EDAEngine().analyze(data, dataset_id=UUID(int=14))
        charts = VisualizationEngine().generate(data, eda)
        selected = any(c.chart_type == "histogram" for c in charts.charts)
        rec.check("visualization", "boundaries", f"missingness/{missing}", missing < 80, selected)
    for count in (19, 20, 21):
        data = pd.DataFrame(
            {"category": pd.Series([str(i) for i in range(count)] * 5, dtype="category")}
        )
        charts = VisualizationEngine().generate(
            data, EDAEngine().analyze(data, dataset_id=UUID(int=14))
        )
        rec.check(
            "visualization",
            "boundaries",
            f"cardinality/{count}",
            count <= 20,
            any(c.chart_type == "bar" for c in charts.charts),
        )
    # x and z are centered and orthogonal. Scale their lengths equally, then
    # y = rho*x + sqrt(1-rho^2)*z has analytically known correlation rho.
    x = [-2.0, -1.0, 0.0, 1.0, 2.0]
    z = [1.0, -2.0, 2.0, -2.0, 1.0]
    scale = math.sqrt(sum(v * v for v in x) / sum(v * v for v in z))
    for rho in (0.6999, 0.7001, -0.7001):
        y = [rho * a + math.sqrt(1 - rho * rho) * b * scale for a, b in zip(x, z, strict=True)]
        data = pd.DataFrame({"a": x, "b": y})
        charts = VisualizationEngine().generate(
            data, EDAEngine().analyze(data, dataset_id=UUID(int=14))
        )
        rec.check(
            "visualization",
            "boundaries",
            f"correlation/{rho}",
            abs(rho) >= 0.7,
            any(c.chart_type == "scatter" for c in charts.charts),
        )
    data = pd.DataFrame(
        {
            "a": [float(i) for i in range(6001)],
            "b": [float(i) * 2 for i in range(6001)],
            "date": pd.date_range("2024-01-01", periods=6001, freq="h"),
        }
    )
    eda = EDAEngine().analyze(data, dataset_id=UUID(int=14))
    charts = VisualizationEngine().generate(data, eda)
    for kind in ("scatter", "line"):
        selected_charts = [c for c in charts.charts if c.chart_type == kind]
        rec.check("visualization", "boundaries", kind + "/present", True, bool(selected_charts))
        rec.check(
            "visualization",
            "boundaries",
            kind + "/sampled",
            True,
            all(
                c.sampling.sample_size == 5000 and c.sampling.sampling_applied
                for c in selected_charts
            ),
        )
    limited = VisualizationEngine(VisualizationOptions(max_total_charts=3)).generate(data, eda)
    rec.check("visualization", "boundaries", "chart_count_cap", 3, len(limited.charts))
    many: dict[str, Any] = {f"c{i}": [None, 1.0, 2.0, 3.0] for i in range(35)}
    data = pd.DataFrame(many)
    charts = VisualizationEngine().generate(
        data, EDAEngine().analyze(data, dataset_id=UUID(int=14))
    )
    missing_chart = next(c for c in charts.charts if c.chart_type == "missingness_bar")
    rec.check(
        "visualization", "boundaries", "missingness_column_cap", 30, len(missing_chart.data_columns)
    )
