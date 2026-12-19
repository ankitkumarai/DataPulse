"""Explicit read-only operations; no expression evaluator or arbitrary query language."""

import math
from functools import cached_property
from uuid import UUID

import pandas as pd

from backend.app.analysis.analysis import EDAEngine
from backend.app.analysis.models import DataSource, EDAOptions, EDAReport
from backend.app.analysis.statistics import numeric_array
from backend.app.ask.chart_builder import build_chart, numeric_series
from backend.app.ask.comparison_executor import compare
from backend.app.ask.errors import AskError
from backend.app.ask.models import (
    AggregateIntent,
    AnswerTable,
    AskIntent,
    AskOptions,
    AskResult,
    Cell,
    ChartIntent,
    ColumnIntent,
    ComparisonIntent,
    CorrelationIntent,
    CreateChartIntent,
    DistinctValuesIntent,
    EqualityCondition,
    Evidence,
    FilteredAggregateIntent,
    FilteredCountIntent,
    FilteredPercentageIntent,
    GroupIntent,
    GroupRankIntent,
    MissingIntent,
    RangeCountIntent,
    RowExtremumIntent,
    TopIntent,
    ValueCountsIntent,
)
from backend.app.ask.validator import columns, validate
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.models import DatasetProfile, ProfileOptions
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.profiling.statistics import numeric_statistics
from backend.app.quality.engine import QualityEngine
from backend.app.visualization.models import ChartType, VisualizationReport
from backend.app.visualization.service import VisualizationService


class Context:
    def __init__(
        self,
        uid: UUID,
        datasets: DatasetService,
        visualizations: VisualizationService,
        options: AskOptions,
    ) -> None:
        self.uid, self.datasets, self.visualizations, self.options = (
            uid,
            datasets,
            visualizations,
            options,
        )
        stored = datasets.get(uid)
        if (
            stored.row_count > options.max_rows
            or stored.column_count > options.max_columns
            or stored.row_count * stored.column_count > options.max_cells
            or any(len(c) > 128 for c in stored.columns)
        ):
            raise AskError(
                "dataset_limit",
                "This dataset exceeds Ask DataForge-AI's row, column, cell, or column-name limits.",
            )

    @cached_property
    def frame(self) -> pd.DataFrame:
        return self.datasets.load_dataframe(self.uid)

    @cached_property
    def profile(self) -> DatasetProfile:
        return DatasetProfiler(ProfileOptions(top_n=20)).profile(self.frame, dataset_id=self.uid)

    @cached_property
    def eda(self) -> EDAReport:
        return EDAEngine(EDAOptions(top_n_categories=20)).analyze_with_profile(
            self.frame, dataset_id=self.uid, source=DataSource.ORIGINAL, profile=self.profile
        )[0]

    @cached_property
    def charts(self) -> VisualizationReport:
        report = self.visualizations.artifacts.get(self.uid)
        if report is None:
            # Reuse Phase 7 with this request's already-loaded frame and EDA.
            report = self.visualizations.generate_profiled_original(self.frame, self.profile)
            self.visualizations.artifacts.remember(report)
        if report.dataset_id != self.uid or report.source != DataSource.ORIGINAL:
            raise AskError("artifact_scope", "Chart artifacts do not match the selected dataset.")
        return report


def aggregation(series: pd.Series, operation: str) -> tuple[int | float | None, int]:
    value: float | None
    if operation == "count":
        count = int(series.notna().sum())
        return count, count
    finite = numeric_array(numeric_series(series)).dropna()
    count = len(finite)
    if not count:
        return None, 0
    if operation == "sum":
        scale = float(finite.abs().max()) or 1.0
        value = math.fsum(float(v) / scale for v in finite) * scale
    else:
        stats = numeric_statistics(finite)
        value = {"mean": stats.mean, "median": stats.median, "min": stats.min, "max": stats.max}[
            operation
        ]
    return (value if value is not None and math.isfinite(value) else None), count


def equality_mask(frame: pd.DataFrame, conditions: tuple[EqualityCondition, ...]) -> pd.Series:
    mask = pd.Series(True, index=frame.index, dtype=bool)
    for condition in conditions:
        source = frame[condition.column]
        normalized = source.astype("string").str.strip().str.casefold()
        target = condition.value.strip().casefold()
        matches = normalized.eq(target).fillna(False)
        if not bool(matches.any()):
            raise AskError(
                "unknown_value",
                f"{condition.value} is not an available value in {condition.column}.",
            )
        mask &= matches
    return mask


def condition_text(conditions: tuple[EqualityCondition, ...]) -> str:
    return " and ".join(f"{condition.column} = {condition.value}" for condition in conditions)


def display_category(value: object) -> str:
    text = str(value)
    if len(text) > 256:
        raise AskError("group_labels", "A category value is too long to display safely.")
    return text


def execute(context: Context, intent: AskIntent, question: str) -> AskResult:
    profile, options = context.profile, context.options
    validate(intent, profile, options)
    if isinstance(intent, ComparisonIntent):
        return AskResult.model_validate(
            {
                "dataset_id": context.uid,
                "question": question,
                "status": "success",
                "intent": intent,
                **compare(context.frame, intent, context.uid, options, equality_mask, aggregation),
            }
        )
    schema = {c.column_name: c for c in profile.columns}
    source: str = "profile"
    version = profile.rule_version
    description = (
        "Phase 2 profile of the stored original; nulls follow the existing ingestion conventions."
    )
    summary = "The requested descriptive result is shown with its evidence."
    answer_type = "summary"
    values: dict[str, Cell] = {}
    rows: list[tuple[Cell, ...]] = []
    headings: tuple[str, ...] = ()
    warnings: list[str] = []
    chart = None
    valid: int | None = None
    value: int | float | None
    truncated = False

    if intent.operation == "dataset_summary":
        values = {
            "rows": profile.row_count,
            "columns": profile.column_count,
            "missing_cells": profile.missing_cell_count,
            "duplicate_rows": profile.duplicate_row_count,
        }
    elif intent.operation == "row_count":
        answer_type = "scalar"
        values = {"row_count": profile.row_count}
        summary = f"The dataset contains {profile.row_count} records."
        description = "Exact number of rows in the stored original dataset."
    elif intent.operation == "duplicate_count":
        answer_type = "scalar"
        values = {"duplicate_rows": profile.duplicate_row_count}
        description = "Exact duplicate rows after the first occurrence (keep=first)."
    elif isinstance(intent, MissingIntent):
        headings = ("column", "missing_count", "missing_percentage")
        selected = sorted(profile.columns, key=lambda c: (-c.missing_count, c.column_name))
        rows = [
            (c.column_name, c.missing_count, c.missing_percentage) for c in selected[: intent.limit]
        ]
        truncated = len(selected) > intent.limit
    elif isinstance(intent, ColumnIntent) and intent.operation in {
        "column_summary",
        "unique_count",
        "outlier_summary",
    }:
        column = schema[intent.column]
        if intent.operation == "unique_count":
            answer_type = "scalar"
            values = {"unique_non_null_values": column.unique_count}
            summary = f"{column.column_name} contains {column.unique_count} unique non-null values."
        elif intent.operation == "outlier_summary":
            stats = column.numeric_statistics
            outliers = stats.outliers if stats else None
            values = {
                "count": outliers.count if outliers else None,
                "percentage": outliers.percentage if outliers else None,
                "status": outliers.status if outliers else "unavailable",
            }
            warnings.append("IQR outliers are investigation candidates, not evidence of errors.")
        else:
            values = {
                "column": column.column_name,
                "semantic_type": column.semantic_type,
                "non_null_count": column.non_null_count,
                "missing_count": column.missing_count,
                "unique_count": column.unique_count,
            }
            stats = column.numeric_statistics
            if stats is not None and column.semantic_type == "numeric":
                values.update(
                    {
                        "mean": stats.mean,
                        "median": stats.median,
                        "min": stats.min,
                        "max": stats.max,
                        "finite_count": stats.finite_count,
                    }
                )
    elif isinstance(intent, AggregateIntent):
        answer_type = "scalar"
        column = schema[intent.column]
        if intent.aggregation == "count":
            value, valid = column.non_null_count, column.non_null_count
        elif intent.aggregation != "sum" and column.numeric_statistics is not None:
            stats = column.numeric_statistics
            assert stats is not None
            value = {
                "mean": stats.mean,
                "median": stats.median,
                "min": stats.min,
                "max": stats.max,
            }[intent.aggregation]
            valid = stats.finite_count
        else:
            value, valid = aggregation(context.frame[intent.column], intent.aggregation)
            source, version = "dataset_computation", "phase13-v1"
        values = {"value": value, "valid_observations": valid}
        label = {
            "mean": "average",
            "sum": "total",
            "median": "median",
            "min": "minimum",
            "max": "maximum",
            "count": "non-null count",
        }[intent.aggregation]
        shown = "not available" if value is None else f"{value:g}"
        summary = f"The {label} {intent.column} is {shown}, based on {valid} valid observations."
        description = (
            "Count uses non-null observations; numeric metrics use finite numeric "
            "observations without source rounding. Numeric-looking CSV values are converted "
            "for this read-only calculation. No filters applied."
        )
    elif isinstance(intent, GroupIntent):
        source, version = "dataset_computation", "phase13-v1"
        headings = ("group", "value", "valid_observations")
        grouped: list[tuple[Cell, ...]] = []
        seen: set[str] = set()
        for key, frame in context.frame.groupby(
            intent.group_by, sort=False, dropna=True, observed=True
        ):
            if len(grouped) >= options.max_groups:
                raise AskError("group_limit", "The result exceeds the configured group limit.")
            label = str(key)
            if len(label) > 128 or label in seen:
                raise AskError(
                    "group_labels",
                    "Group labels are too long or cannot be represented unambiguously.",
                )
            seen.add(label)
            value, count = aggregation(frame[intent.measure], intent.aggregation)
            grouped.append((label, value, count))
        if intent.order == "group":
            grouped.sort(key=lambda row: str(row[0]))
        else:
            direction = -1 if intent.order == "descending" else 1
            grouped.sort(
                key=lambda row: (row[1] is None, direction * float(row[1] or 0), str(row[0]))
            )
        rows = grouped[: intent.limit]
        truncated = len(grouped) > intent.limit
        valid = sum(int(row[2] or 0) for row in grouped)
        description = (
            "Explicit bounded group aggregation on original data. Null group keys are excluded; "
            "count counts non-null measures; other metrics exclude nonfinite measures. "
            "No filters applied."
        )
        warnings.append(
            "Group differences are descriptive and do not establish causality or significance."
        )
    elif isinstance(intent, RowExtremumIntent):
        source, version = "dataset_computation", "phase13-v1"
        numeric = numeric_series(context.frame[intent.measure])
        valid_mask = numeric.notna()
        valid = int(valid_mask.sum())
        if not valid:
            raise AskError("result_unavailable", "No valid numeric values are available.")
        extreme = float(
            numeric.loc[valid_mask].max()
            if intent.direction == "highest"
            else numeric.loc[valid_mask].min()
        )
        selected_positions = [
            position
            for position, value_at_row in enumerate(numeric.tolist())
            if value_at_row is not None
            and not pd.isna(value_at_row)
            and float(value_at_row) == extreme
        ]
        heading = intent.label or "row"
        headings = (heading, intent.measure)
        for position in selected_positions[: options.max_result_rows]:
            identity: Cell = position + 1
            if intent.label is not None:
                raw = context.frame.iloc[position][intent.label]
                identity = None if pd.isna(raw) else str(raw)[:256]
            rows.append((identity, extreme))
        truncated = len(selected_positions) > len(rows)
        values = {
            "value": extreme,
            "matching_rows": len(selected_positions),
            "valid_observations": valid,
        }
        first = rows[0][0]
        subject = f"{heading} {first}" if intent.label is None else str(first)
        summary = f"{subject} has the {intent.direction} {intent.measure}: {extreme:g}."
        if len(selected_positions) > 1:
            summary = (
                f"{len(selected_positions)} rows share the {intent.direction} {intent.measure} "
                f"of {extreme:g}."
            )
            warnings.append("All tied rows are shown within the result limit.")
        description = (
            "Exact highest or lowest finite value in the requested column. "
            "Numeric-looking CSV values are converted only for this read-only calculation."
        )
    elif isinstance(intent, RangeCountIntent):
        source, version = "dataset_computation", "phase13-v1"
        numeric = numeric_series(context.frame[intent.column])
        finite = numeric.dropna()
        valid = len(finite)
        count = int(finite.between(intent.minimum, intent.maximum, inclusive="both").sum())
        answer_type = "scalar"
        values = {
            "count": count,
            "minimum": intent.minimum,
            "maximum": intent.maximum,
            "valid_observations": valid,
        }
        summary = (
            f"{count} rows have {intent.column} from {intent.minimum:g} to "
            f"{intent.maximum:g}, including both endpoints."
        )
        description = (
            "Inclusive numeric range count over finite values in the stored original. "
            "Numeric-looking CSV values are converted only for this read-only calculation."
        )
    elif isinstance(intent, DistinctValuesIntent):
        source, version = "dataset_computation", "phase13-v1"
        distinct_values: list[str] = []
        distinct_seen: set[str] = set()
        for raw in context.frame[intent.column].dropna():
            value_text = display_category(raw)
            key = value_text.casefold()
            if key not in distinct_seen:
                distinct_seen.add(key)
                distinct_values.append(value_text)
        rows = [(value_text,) for value_text in distinct_values[: intent.limit]]
        headings = (intent.column,)
        valid = len(distinct_values)
        truncated = len(distinct_values) > len(rows)
        summary = (
            f"{intent.column} has {len(distinct_values)} values: "
            + ", ".join(distinct_values[: intent.limit])
            + ("." if not truncated else ", and more.")
        )
        description = "Distinct non-null values in source order from the stored original."
    elif isinstance(intent, FilteredCountIntent):
        source, version = "dataset_computation", "phase13-v1"
        mask = equality_mask(context.frame, intent.conditions)
        count = int(mask.sum())
        answer_type = "scalar"
        valid = len(context.frame)
        values = {"count": count, "total_rows": valid}
        summary = f"{count} records match {condition_text(intent.conditions)}."
        description = "Exact row count where all requested equality conditions match."
    elif isinstance(intent, FilteredAggregateIntent):
        source, version = "dataset_computation", "phase13-v1"
        mask = equality_mask(context.frame, intent.conditions)
        value, valid = aggregation(context.frame.loc[mask, intent.column], intent.aggregation)
        answer_type = "scalar"
        values = {
            "value": value,
            "matching_rows": int(mask.sum()),
            "valid_observations": valid,
        }
        aggregate_label = "average" if intent.aggregation == "mean" else intent.aggregation
        shown = "not available" if value is None else f"{value:g}"
        summary = (
            f"The {aggregate_label} {intent.column} for {condition_text(intent.conditions)} "
            f"is {shown}, based on {valid} valid observations."
        )
        description = (
            "Bounded numeric aggregation after applying all requested equality conditions."
        )
    elif isinstance(intent, ValueCountsIntent):
        source, version = "dataset_computation", "phase13-v1"
        mask = (
            equality_mask(context.frame, intent.conditions)
            if intent.conditions
            else pd.Series(True, index=context.frame.index, dtype=bool)
        )
        series = context.frame.loc[mask, intent.column].dropna()
        counts: dict[str, int] = {}
        for raw in series:
            label = display_category(raw)
            counts[label] = counts.get(label, 0) + 1
        count_pairs = list(counts.items())
        rows = [
            (category, count, round(count / len(series) * 100, 6) if len(series) else 0.0)
            for category, count in count_pairs[: intent.limit]
        ]
        headings = (intent.column, "count", "percentage")
        valid = len(series)
        truncated = len(count_pairs) > len(rows)
        summary = "; ".join(
            f"{category}: {count}" for category, count in count_pairs[: intent.limit]
        )
        if not summary:
            summary = f"No non-null {intent.column} values matched."
        description = "Exact non-null value counts in source order" + (
            f" after applying {condition_text(intent.conditions)}."
            if intent.conditions
            else " from the stored original."
        )
    elif isinstance(intent, GroupRankIntent):
        source, version = "dataset_computation", "phase13-v1"
        mask = equality_mask(context.frame, intent.conditions)
        rank_counts: dict[str, int] = {}
        for raw in context.frame.loc[mask, intent.group_by].dropna():
            label = display_category(raw)
            rank_counts[label] = rank_counts.get(label, 0) + 1
        direction = -1 if intent.direction == "highest" else 1
        ranked = sorted(rank_counts.items(), key=lambda item: (direction * item[1], item[0]))
        rows = [(group, count) for group, count in ranked[: intent.limit]]
        headings = (intent.group_by, "count")
        valid = int(mask.sum())
        truncated = len(ranked) > len(rows)
        if ranked:
            summary = (
                f"{ranked[0][0]} has the {intent.direction} matching count: "
                f"{ranked[0][1]} ({condition_text(intent.conditions)})."
            )
        else:
            summary = f"No groups match {condition_text(intent.conditions)}."
        description = "Groups ranked by exact row counts after equality conditions."
    elif isinstance(intent, FilteredPercentageIntent):
        source, version = "dataset_computation", "phase13-v1"
        mask = equality_mask(context.frame, intent.conditions)
        count = int(mask.sum())
        total = len(context.frame)
        percentage = round(count / total * 100, 6) if total else 0.0
        answer_type = "scalar"
        valid = total
        values = {"count": count, "total_rows": total, "percentage": percentage}
        summary = (
            f"{percentage:g}% of records match {condition_text(intent.conditions)} "
            f"({count} of {total})."
        )
        description = "Matching rows divided by all rows in the stored original."
    elif isinstance(intent, TopIntent):
        column = schema[intent.column]
        categories = column.categorical_statistics
        assert categories is not None
        headings = ("category", "count", "percentage")
        rows = [(c.value, c.count, c.percentage) for c in categories.top_categories[: intent.limit]]
        truncated = column.unique_count > len(rows)
        if any(c.value_truncated for c in categories.top_categories[: intent.limit]):
            warnings.append("Some category labels are truncated in the source profile.")
    elif isinstance(intent, CorrelationIntent):
        source, version = "eda", context.eda.analysis_version
        correlations = context.eda.correlations
        description = (
            correlations.unavailable_policy + " Pearson association does not establish causality."
        )
        if intent.column_a is not None and intent.column_b is not None:
            if (
                intent.column_a not in correlations.columns
                or intent.column_b not in correlations.columns
            ):
                raise AskError(
                    "unavailable_correlation",
                    "The existing EDA excludes this pair "
                    "or has insufficient eligible observations.",
                )
            a, b = (
                correlations.columns.index(intent.column_a),
                correlations.columns.index(intent.column_b),
            )
            answer_type = "scalar"
            valid = correlations.pair_counts[a][b]
            values = {"pearson_r": correlations.matrix[a][b], "pair_count": valid}
        else:
            headings = ("column_a", "column_b", "pearson_r", "pair_count")
            pairs = sorted(
                correlations.strong_pairs,
                key=lambda p: (-abs(p.correlation), p.column_a, p.column_b),
            )
            rows = [
                (p.column_a, p.column_b, p.correlation, p.pair_count) for p in pairs[: intent.limit]
            ]
            truncated = len(pairs) > intent.limit
            warnings.append(
                "Only pairs meeting the existing EDA strong-correlation threshold are listed."
            )
    elif intent.operation == "quality_summary":
        quality = QualityEngine().evaluate(profile)
        source, version = "quality", "phase3-v1"
        values = {"score": quality.overall_score, "issue_count": quality.total_issues}
        headings = ("severity", "column", "issue", "recommendation")
        rows = [
            (i.severity.value, i.column_name, i.message, i.recommendation)
            for i in quality.issues[: options.max_result_rows]
        ]
        truncated = len(quality.issues) > len(rows)
        warnings.append("Quality scores are engineering heuristics, not statistical validation.")
    elif intent.operation == "eda_summary":
        eda = context.eda
        source, version = "eda", eda.analysis_version
        summary = eda.summary
        headings = ("type", "finding")
        rows = [(f.type.value, f.message) for f in eda.findings[: options.max_result_rows]]
        truncated = len(eda.findings) > len(rows)
    elif isinstance(intent, CreateChartIntent):
        source, version = "dataset_computation", "phase13-v1"
        chart = build_chart(context.frame, intent)
        valid = chart.sampling.population_size
        answer_type = "chart"
        summary = f"Created a {intent.chart_type} chart using {', '.join(columns(intent))}."
        description = (
            "Bounded chart generated from the explicitly requested columns in the stored original."
        )
        warnings.extend(chart.warnings[:8])
    elif isinstance(intent, ChartIntent) or (
        isinstance(intent, ColumnIntent) and intent.operation == "distribution"
    ):
        kind = intent.chart_type if isinstance(intent, ChartIntent) else ChartType.HISTOGRAM
        requested = intent.columns if isinstance(intent, ChartIntent) else (intent.column,)
        matches = [
            c
            for c in context.charts.charts
            if c.chart_type == kind and set(requested).issubset(c.data_columns)
        ]
        if not matches:
            raise AskError(
                "chart_unavailable",
                "No equivalent chart exists under the current visualization rules. "
                "Try another eligible column or open Visualizations.",
            )
        if len(matches) > 1:
            raise AskError(
                "ambiguous_chart", "Multiple charts match. Specify the relevant column names."
            )
        chart = matches[0]
        valid = chart.sampling.sample_size
        answer_type, source, version = (
            "chart",
            "visualization",
            context.charts.visualization_version,
        )
        description = (
            "Existing Phase 7 chart specification, with its original sampling and warnings."
        )
        warnings.extend(chart.warnings[:8])
    else:
        raise AskError("unsupported_intent", "The requested operation is not supported.")
    if headings:
        answer_type = "table"
    if truncated:
        warnings.append("Output is truncated to the configured result/artifact limit.")
    if any(value is None for value in values.values()):
        warnings.append("Null means unavailable or unrepresentable, not zero.")
    evidence = Evidence.model_validate(
        {
            "source": source,
            "dataset_id": context.uid,
            "columns": columns(intent),
            "operation": intent.operation,
            "description": description,
            "valid_observations": valid,
            "artifact_version": version,
        }
    )
    return AskResult.model_validate(
        {
            "dataset_id": context.uid,
            "question": question,
            "status": "success",
            "answer_type": answer_type,
            "summary": summary,
            "intent": intent,
            "values": values,
            "table": AnswerTable(columns=headings, rows=tuple(rows)) if headings else None,
            "chart": chart,
            "evidence": (evidence,),
            "warnings": tuple(warnings),
            "execution_metadata": {"truncated": truncated},
        }
    )
