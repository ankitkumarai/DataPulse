"""Measured baselines, never a wall-clock pass/fail gate."""

import asyncio
import math
import statistics
import time
import tracemalloc
from collections import defaultdict
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource
from backend.app.ask.models import AskRequest
from backend.app.ask.service import AskService
from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.decision.engine import CleaningDecisionEngine
from backend.app.evaluation.settings import evaluation_settings
from backend.app.ingestion.registry import InMemoryDatasetRegistry
from backend.app.ingestion.service import DatasetService
from backend.app.insights.generator import InsightEngine
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.quality.engine import QualityEngine
from backend.app.reports.composer import ReportComposer
from backend.app.visualization.service import VisualizationEngine, VisualizationService


def measure(directory: Path, sizes: list[int], repetitions: int = 3) -> dict[str, Any]:
    output = {}
    for rows in sizes:
        data = pd.DataFrame(
            {
                "record_id": range(rows),
                "amount": [float(i % 101) + 0.5 for i in range(rows)],
                "profit": [float(i % 101) * 2 + 0.25 for i in range(rows)],
                "region": ["East" if i % 2 else "West" for i in range(rows)],
            }
        )
        payload = data.to_csv(index=False).encode()
        timings: dict[str, list[float]] = defaultdict(list)

        def timed(
            name: str,
            call: Callable[..., Any],
            *args: Any,
            samples: dict[str, list[float]] = timings,
            **kwargs: Any,
        ) -> Any:
            start = time.perf_counter()
            result = call(*args, **kwargs)
            samples[name].append((time.perf_counter() - start) * 1000)
            return result

        datasets = DatasetService(
            evaluation_settings(directory / str(rows)), InMemoryDatasetRegistry()
        )
        for _ in range(repetitions):
            stored = timed("ingestion_csv", datasets.ingest, BytesIO(payload), "performance.csv")
            profile = timed("profiling", DatasetProfiler().profile, data, dataset_id=UUID(int=14))
            quality = timed("quality", QualityEngine().evaluate, profile)
            decision = timed("decision", CleaningDecisionEngine().evaluate, profile, quality)
            timed("cleaning", CleaningPipeline().run, data, decision.to_execution_plan())
            eda = timed(
                "eda",
                EDAEngine().analyze_with_profile,
                data,
                dataset_id=UUID(int=14),
                source=DataSource.ORIGINAL,
                profile=profile,
            )[0]
            charts = timed("visualization", VisualizationEngine().generate, data, eda)
            insights = timed("insights", InsightEngine().generate, eda, profile, quality, charts)
            timed(
                "report",
                ReportComposer().compose,
                profile,
                source=DataSource.ORIGINAL,
                quality=quality,
                plan=decision,
                eda=eda,
                visualizations=charts,
                insights=insights,
            )
            ask = AskService(datasets, VisualizationService(datasets))
            answer = timed(
                "ask_csv_summary",
                asyncio.run,
                ask.ask(stored.dataset_id, AskRequest(question="Summarize the dataset")),
            )
            if answer.status != "success":
                raise RuntimeError("Performance benchmark Ask request did not succeed")
            datasets.delete(stored.dataset_id)
        # Separate instrumentation so allocation tracing does not distort elapsed timings.
        tracemalloc.start()
        DatasetProfiler().profile(data, dataset_id=UUID(int=14))
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        output[str(rows)] = {
            "rows": rows,
            "columns": 4,
            "repetitions": repetitions,
            "profiling_peak_python_bytes": peak,
            "stages": {
                name: {
                    "cold_ms": values[0],
                    "warm_median_ms": statistics.median(values[1:]) if len(values) > 1 else None,
                    "median_ms": statistics.median(values),
                    "p95_ms": sorted(values)[math.ceil(0.95 * len(values)) - 1],
                    "samples_ms": values,
                }
                for name, values in timings.items()
            },
        }
    return output
