"""Domain benchmarks with independent arithmetic and explicit contract checks."""

import math
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource
from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.decision.engine import CleaningDecisionEngine
from backend.app.evaluation.assertions import ComponentFailure, Recorder
from backend.app.evaluation.datasets import frame
from backend.app.evaluation.metrics import categories, numbers, pearson, quantile
from backend.app.insights.generator import InsightEngine
from backend.app.profiling.models import ProfileOptions
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.quality.engine import QualityEngine
from backend.app.reports.composer import ReportComposer
from backend.app.visualization.service import VisualizationEngine


def stage(component: str, call: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return call(*args, **kwargs)
    except Exception as error:
        raise ComponentFailure(component, error) from error


def pipeline(data: pd.DataFrame, name: str) -> dict[str, Any]:
    uid = uuid5(NAMESPACE_URL, "dataforge-ai-evaluation/1.0/" + name)
    profile = stage(
        "profiling", DatasetProfiler(ProfileOptions(top_n=10)).profile, data, dataset_id=uid
    )
    quality = stage("quality", QualityEngine().evaluate, profile)
    decision = stage("decision", CleaningDecisionEngine().evaluate, profile, quality)
    cleaned = stage("cleaning", CleaningPipeline().run, data, decision.to_execution_plan())
    eda = stage(
        "eda",
        EDAEngine().analyze_with_profile,
        data,
        dataset_id=uid,
        source=DataSource.ORIGINAL,
        profile=profile,
    )[0]
    charts = stage("visualization", VisualizationEngine().generate, data, eda)
    insights = stage("insights", InsightEngine().generate, eda, profile, quality, charts)
    report = stage(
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
    return dict(
        profile=profile,
        quality=quality,
        cleaning_plan=decision,
        cleaned_data=cleaned.cleaned_dataframe,
        cleaning_audit=cleaned.metadata,
        eda=eda,
        visualizations=charts,
        insights=insights,
        report=report,
    )


def raw(column: dict[str, Any]) -> list[Any]:
    return [float(v["nonfinite"]) if isinstance(v, dict) else v for v in column["values"]]


def quality_truth(spec: dict[str, Any]) -> dict[str, float | None]:
    columns = spec["columns"]
    missing = sum(v is None for c in columns.values() for v in c["values"])
    numeric = [c for c in columns.values() if c["dtype"] in {"float64", "int64", "Int64"}]
    observed = [v for c in numeric for v in raw(c) if v is not None]
    seen = fragmented = outliers = finite_count = 0
    for c in columns.values():
        if c["semantic_type"] in {"categorical", "boolean"}:
            groups: dict[str, list[int]] = defaultdict(list)
            for value, count in categories(raw(c)):
                groups[value.strip().casefold()].append(count)
                seen += count
            fragmented += sum(sum(counts) - max(counts) for counts in groups.values())
        if c["semantic_type"] == "numeric":
            finite = [v for v in raw(c) if v is not None and math.isfinite(v)]
            stats = numbers(raw(c))
            if len(finite) >= 4 and stats["iqr"] and stats["iqr"] > 0:
                finite_count += len(finite)
                outliers += sum(
                    v < stats["q1"] - 1.5 * stats["iqr"] or v > stats["q3"] + 1.5 * stats["iqr"]
                    for v in finite
                )

    def score(bad: int, total: int) -> float | None:
        return round(100 * (1 - bad / total), 2) if total else None

    result = {
        "completeness": score(missing, spec["row_count"] * spec["column_count"]),
        "uniqueness": score(spec["duplicate_rows"], spec["row_count"]),
        "validity": score(sum(not math.isfinite(v) for v in observed), len(observed)),
        "consistency": score(fragmented, seen),
        "outlier_health": score(outliers, finite_count),
    }
    weights = dict(
        completeness=0.30, uniqueness=0.20, validity=0.20, consistency=0.15, outlier_health=0.15
    )
    denominator = sum(weights[k] for k, v in result.items() if v is not None)
    result["overall"] = (
        round(sum(weights[k] * v for k, v in result.items() if v is not None) / denominator, 2)
        if denominator
        else None
    )
    return result


def evaluate_domain(name: str, spec: dict[str, Any], rec: Recorder) -> dict[str, Any]:
    data = frame(spec)
    original = data.copy(deep=True)
    artifacts = pipeline(data, name)
    profile, eda = artifacts["profile"], artifacts["eda"]
    for metric, expected in (
        ("row_count", spec["row_count"]),
        ("column_count", spec["column_count"]),
        ("duplicate_row_count", spec["duplicate_rows"]),
    ):
        rec.check("profiling", name, metric, expected, getattr(profile, metric))
    for actual in profile.columns:
        column = spec["columns"][actual.column_name]
        values = raw(column)
        missing = values.count(None)
        for metric, expected in {
            "semantic_type": column["semantic_type"],
            "pandas_dtype": column["dtype"],
            "missing_count": missing,
            "unique_count": len(set(v for v in values if v is not None)),
        }.items():
            rec.check(
                "profiling",
                name,
                f"{actual.column_name}/{metric}",
                expected,
                getattr(actual, metric),
            )
    expected_scores = quality_truth(spec)
    actual_scores = {d.dimension.value: d.score for d in artifacts["quality"].dimensions}
    actual_scores["overall"] = artifacts["quality"].overall_score
    for key, expected in expected_scores.items():
        rec.check("quality", name, key, expected, actual_scores[key], 1e-9, "absolute_error")
    expected_numeric = sorted(
        k for k, c in spec["columns"].items() if c["semantic_type"] == "numeric" and k != "id"
    )
    rec.check(
        "eda",
        name,
        "numeric_selection",
        expected_numeric,
        [n.column_name for n in eda.numeric_analysis],
    )
    for numeric in eda.numeric_analysis:
        values = raw(spec["columns"][numeric.column_name])
        stats = numbers(values)
        for metric, expected in stats.items():
            rec.check(
                "eda",
                name,
                f"{numeric.column_name}/{metric}",
                expected,
                getattr(numeric.statistics, metric),
                1e-9,
                "absolute_error",
            )
        finite = [v for v in values if v is not None and math.isfinite(v)]
        for key, q in (("p01", 0.01), ("p05", 0.05), ("p95", 0.95), ("p99", 0.99)):
            rec.check(
                "eda",
                name,
                f"{numeric.column_name}/{key}",
                quantile(finite, q),
                numeric.quantiles[key],
                1e-9,
            )
    for cat in eda.categorical_analysis:
        values = raw(spec["columns"][cat.column_name])
        rec.check(
            "eda",
            name,
            f"{cat.column_name}/frequencies",
            categories(values),
            [(c.value, c.count) for c in cat.top_values],
        )
        rec.check(
            "eda",
            name,
            f"{cat.column_name}/uniqueness",
            len(set(v for v in values if v is not None)),
            cat.unique_count,
        )
    for date in eda.datetime_analysis:
        values = [
            datetime.fromisoformat(v)
            for v in raw(spec["columns"][date.column_name])
            if v is not None
        ]
        for metric, expected in {
            "minimum_datetime": min(values).isoformat() if values else None,
            "maximum_datetime": max(values).isoformat() if values else None,
            "date_range_seconds": (max(values) - min(values)).total_seconds() if values else None,
        }.items():
            rec.check(
                "eda",
                name,
                f"{date.column_name}/{metric}",
                expected,
                getattr(date.statistics, metric),
            )
    for i, a in enumerate(eda.correlations.columns):
        for j, b in enumerate(eda.correlations.columns):
            rec.check(
                "eda",
                name,
                f"pearson/{a}/{b}",
                pearson(raw(spec["columns"][a]), raw(spec["columns"][b])),
                eda.correlations.matrix[i][j],
                1e-9,
            )
    rec.check("cleaning", name, "input_unchanged", True, data.equals(original))
    rec.check(
        "cleaning",
        name,
        "postconditions",
        True,
        artifacts["cleaning_audit"].validation_result.passed,
    )
    charts = artifacts["visualizations"]
    rec.check("visualization", name, "chart_limit", True, len(charts.charts) <= 30)
    protected = {k for k, c in spec["columns"].items() if c["semantic_type"] == "identifier"}
    protected |= {"id"} if "id" in spec["columns"] else set()
    rec.check(
        "visualization",
        name,
        "identifier_exclusion",
        True,
        all(not protected.intersection(c.data_columns) for c in charts.charts),
    )
    rec.check(
        "visualization",
        name,
        "point_limits",
        True,
        all(
            c.sampling.sample_size <= 5000
            for c in charts.charts
            if c.chart_type in {"line", "scatter"}
        ),
    )
    rec.check(
        "visualization",
        name,
        "correlation_threshold",
        True,
        all(
            abs(c.evidence["correlation"]) >= 0.7
            for c in charts.charts
            if c.chart_type == "scatter"
        ),
    )
    insights = artifacts["insights"]
    expected_missing = sorted(
        k
        for k, c in spec["columns"].items()
        if spec["row_count"] and c["values"].count(None) / spec["row_count"] >= 0.2
    )
    actual_missing = sorted(
        i.columns[0] for i in insights.insights if i.insight_type == "missingness"
    )
    rec.check("insights", name, "missingness_selection", expected_missing, actual_missing)
    for item in insights.insights:
        sources = {
            "missingness": "eda.missingness",
            "distribution": "eda.numeric_analysis",
            "outlier": "eda.numeric_analysis.outliers",
            "correlation": "eda.correlations.strong_pairs",
            "categorical": "eda.categorical_analysis",
            "temporal": "eda.datetime_analysis",
            "cardinality": "profile.columns",
            "data_quality": "quality.dimensions",
        }
        rec.check(
            "insights",
            name,
            f"{item.insight_id}/source",
            sources[item.insight_type.value],
            item.source,
        )
        rec.check(
            "insights",
            name,
            f"{item.insight_id}/grounded",
            True,
            bool(item.source and item.evidence) and not item.llm_generated,
        )
        if item.insight_type == "missingness":
            expected = (
                spec["columns"][item.columns[0]]["values"].count(None) * 100 / spec["row_count"]
            )
            rec.check(
                "insights", name, f"{item.insight_id}/value", expected, item.evidence["value"], 1e-9
            )
        elif item.insight_type == "correlation":
            expected = pearson(*(raw(spec["columns"][c]) for c in item.columns))
            rec.check(
                "insights", name, f"{item.insight_id}/value", expected, item.evidence["value"], 1e-9
            )
        else:
            values = raw(spec["columns"][item.columns[0]]) if item.columns else []
            observed = [v for v in values if v is not None]
            expected_value: Any
            if item.insight_type == "data_quality":
                expected_value = expected_scores[str(item.evidence["dimension"])]
            elif item.insight_type == "cardinality":
                expected_value = len(set(observed)) * 100 / len(observed)
            elif item.insight_type == "categorical":
                expected_value = categories(values)[0][1] * 100 / len(observed)
            elif item.insight_type == "temporal":
                dates = [datetime.fromisoformat(v) for v in observed]
                expected_value = (max(dates) - min(dates)).total_seconds()
            elif item.insight_type == "outlier":
                stats = numbers(values)
                expected_value = sum(
                    v < stats["q1"] - 1.5 * stats["iqr"] or v > stats["q3"] + 1.5 * stats["iqr"]
                    for v in observed
                    if math.isfinite(v)
                )
            else:
                stats = numbers(values)
                if stats["finite_count"] < 2:
                    expected_value = "insufficient_data"
                elif stats["min"] == stats["max"]:
                    expected_value = "constant"
                elif stats["skewness"] is None:
                    expected_value = "insufficient_data"
                elif abs(stats["skewness"]) < 0.5:
                    expected_value = "approximately_symmetric"
                else:
                    expected_value = "right_skewed" if stats["skewness"] > 0 else "left_skewed"
            rec.check(
                "insights",
                name,
                f"{item.insight_id}/value",
                expected_value,
                item.evidence["value"],
                1e-9,
            )
    report = artifacts["report"]
    rec.check("report", name, "row_count", spec["row_count"], report.dataset.row_count)
    for key in ("quality", "eda", "visualizations", "insights"):
        rec.check("report", name, f"exact_copy/{key}", True, getattr(report, key) == artifacts[key])
    rec.check(
        "report",
        name,
        "plan_copy",
        True,
        report.cleaning.proposed_plan == artifacts["cleaning_plan"],
    )
    rec.check("report", name, "limitations_preserved", 6, len(report.limitations))
    rec.check(
        "report", name, "eda_limitations_preserved", True, report.eda.limitations == eda.limitations
    )
    with (
        patch.object(DatasetProfiler, "profile", side_effect=RuntimeError("recomputation")),
        patch.object(EDAEngine, "analyze", side_effect=RuntimeError("recomputation")),
        patch.object(VisualizationEngine, "generate", side_effect=RuntimeError("recomputation")),
    ):
        later = ReportComposer().compose(
            profile,
            source=DataSource.ORIGINAL,
            quality=artifacts["quality"],
            plan=artifacts["cleaning_plan"],
            eda=eda,
            visualizations=charts,
            insights=insights,
            generated_at=report.generated_at + timedelta(days=1),
        )
    rec.check("report", name, "timestamp_independent_identity", report.report_id, later.report_id)
    rec.check("report", name, "warnings_preserved", True, report.warnings == later.warnings)
    return artifacts
