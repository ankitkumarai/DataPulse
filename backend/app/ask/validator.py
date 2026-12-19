"""Resolve all references against this dataset's Phase 2 semantic schema."""

from backend.app.ask.errors import AskError
from backend.app.ask.models import (
    AggregateIntent,
    AskIntent,
    AskOptions,
    ChartIntent,
    ColumnIntent,
    ComparisonIntent,
    CorrelationIntent,
    CreateChartIntent,
    DistinctValuesIntent,
    EqualityCondition,
    FilteredAggregateIntent,
    FilteredCountIntent,
    FilteredPercentageIntent,
    GroupIntent,
    GroupRankIntent,
    RangeCountIntent,
    RowExtremumIntent,
    TopIntent,
    ValueCountsIntent,
)
from backend.app.profiling.models import ColumnProfile, DatasetProfile


def columns(intent: AskIntent) -> tuple[str, ...]:
    if isinstance(intent, ComparisonIntent):
        return tuple(
            dict.fromkeys(
                [c for c in (intent.group_by, intent.measure, intent.event_column) if c]
                + [c.column for c in (*intent.conditions, *intent.numeric_conditions)]
            )
        )
    if isinstance(intent, (ColumnIntent, AggregateIntent, TopIntent)):
        return (intent.column,)
    if isinstance(intent, GroupIntent):
        return (intent.group_by, intent.measure)
    if isinstance(intent, CorrelationIntent):
        return tuple(c for c in (intent.column_a, intent.column_b) if c is not None)
    if isinstance(intent, RowExtremumIntent):
        return (intent.measure,) + ((intent.label,) if intent.label is not None else ())
    if isinstance(intent, RangeCountIntent):
        return (intent.column,)
    if isinstance(intent, DistinctValuesIntent):
        return (intent.column,)
    if isinstance(intent, FilteredCountIntent | FilteredPercentageIntent):
        return tuple(condition.column for condition in intent.conditions)
    if isinstance(intent, FilteredAggregateIntent):
        return (intent.column,) + tuple(condition.column for condition in intent.conditions)
    if isinstance(intent, ValueCountsIntent):
        return (intent.column,) + tuple(condition.column for condition in intent.conditions)
    if isinstance(intent, GroupRankIntent):
        return (intent.group_by,) + tuple(condition.column for condition in intent.conditions)
    if isinstance(intent, ChartIntent):
        return intent.columns
    if isinstance(intent, CreateChartIntent):
        return (intent.x_column,) + ((intent.y_column,) if intent.y_column is not None else ())
    return ()


def numeric(column: ColumnProfile) -> None:
    if (
        not (column.semantic_type == "numeric" or column.numeric_like)
        or column.is_potential_identifier
        or any(s in column.identifier_signals for s in ("name", "uuid_pattern"))
        or (
            column.numeric_statistics is not None
            and column.numeric_statistics.unrepresentable_count > 0
        )
    ):
        raise AskError(
            "incompatible_type",
            "This operation requires an eligible numeric column; identifiers are excluded.",
        )


def condition_columns(conditions: tuple[EqualityCondition, ...]) -> tuple[str, ...]:
    return tuple(condition.column for condition in conditions)


def bounded_categories(column: ColumnProfile, options: AskOptions) -> None:
    if column.is_potential_identifier or column.unique_count > options.max_groups:
        raise AskError(
            "incompatible_type",
            "This operation requires a bounded category column rather than an identifier.",
        )


def validate(intent: AskIntent, profile: DatasetProfile, options: AskOptions) -> None:
    schema = {c.column_name: c for c in profile.columns}
    for name in columns(intent):
        if name not in schema:
            raise AskError(
                "unknown_column",
                "A referenced column does not exist in the selected dataset. Use its exact name.",
            )
    if getattr(intent, "limit", 1) > options.max_result_rows:
        raise AskError("result_limit", "The requested result exceeds the configured row limit.")
    if isinstance(intent, ComparisonIntent):
        for name in (intent.group_by, intent.event_column):
            if name:
                bounded_categories(schema[name], options)
        if intent.measure:
            numeric(schema[intent.measure])
        for condition in intent.numeric_conditions:
            numeric(schema[condition.column])
        for condition in intent.conditions:
            bounded_categories(schema[condition.column], options)
    if isinstance(intent, AggregateIntent) and intent.aggregation != "count":
        numeric(schema[intent.column])
    if isinstance(intent, ColumnIntent) and intent.operation in {"distribution", "outlier_summary"}:
        numeric(schema[intent.column])
    if isinstance(intent, (GroupIntent, TopIntent)):
        group = schema[intent.group_by if isinstance(intent, GroupIntent) else intent.column]
        if group.semantic_type not in {"categorical", "boolean"} or group.is_potential_identifier:
            raise AskError(
                "incompatible_type",
                "Grouping and category counts require a categorical or boolean column, "
                "not identifiers or free text.",
            )
        if isinstance(intent, GroupIntent):
            if group.unique_count > options.max_groups:
                raise AskError("group_limit", "This column exceeds the configured group limit.")
            if intent.aggregation != "count":
                numeric(schema[intent.measure])
    if isinstance(intent, CorrelationIntent):
        if (intent.column_a is None) != (intent.column_b is None):
            raise AskError("invalid_intent", "Specify both correlation columns or neither.")
        if intent.column_a == intent.column_b and intent.column_a is not None:
            raise AskError("invalid_intent", "Choose two different columns for a relationship.")
        for name in columns(intent):
            numeric(schema[name])
    if isinstance(intent, RowExtremumIntent):
        numeric(schema[intent.measure])
    if isinstance(intent, RangeCountIntent):
        numeric(schema[intent.column])
    filtered = (
        intent.conditions
        if isinstance(
            intent,
            FilteredCountIntent
            | FilteredAggregateIntent
            | ValueCountsIntent
            | GroupRankIntent
            | FilteredPercentageIntent,
        )
        else ()
    )
    if filtered:
        names = condition_columns(filtered)
        if len(names) != len(set(names)):
            raise AskError("invalid_intent", "Use at most one equality value for each column.")
        for name in names:
            bounded_categories(schema[name], options)
    if isinstance(intent, FilteredAggregateIntent) and intent.aggregation != "count":
        numeric(schema[intent.column])
    if isinstance(intent, (DistinctValuesIntent, ValueCountsIntent)):
        bounded_categories(schema[intent.column], options)
    if isinstance(intent, GroupRankIntent):
        bounded_categories(schema[intent.group_by], options)
    if isinstance(intent, ChartIntent):
        for name in intent.columns:
            column = schema[name]
            if column.is_potential_identifier or column.semantic_type in {
                "identifier",
                "text",
                "unknown",
            }:
                raise AskError(
                    "incompatible_type", "This column is not eligible for visualization lookup."
                )
    if isinstance(intent, CreateChartIntent):
        x = schema[intent.x_column]
        y = schema[intent.y_column] if intent.y_column is not None else None
        if intent.chart_type in {"histogram", "box"}:
            if y is not None:
                raise AskError("invalid_intent", "This chart type accepts one numeric column.")
            numeric(x)
        elif intent.chart_type == "scatter":
            if y is None:
                raise AskError("invalid_intent", "A scatter chart needs two numeric columns.")
            numeric(x)
            numeric(y)
        elif intent.chart_type in {"line", "area"}:
            if y is None:
                raise AskError("invalid_intent", "A line or area chart needs two columns.")
            if x.is_potential_identifier or x.semantic_type in {"identifier", "unknown"}:
                raise AskError("incompatible_type", "The horizontal chart column is not eligible.")
            numeric(y)
        elif intent.chart_type in {"pie", "donut"}:
            if y is not None:
                raise AskError(
                    "invalid_intent", "A pie or donut chart accepts one category column."
                )
            if x.semantic_type not in {"categorical", "boolean"} or x.is_potential_identifier:
                raise AskError("incompatible_type", "This chart needs a categorical column.")
            if x.unique_count > 20:
                raise AskError("group_limit", "This column has too many categories for this chart.")
        elif intent.chart_type == "bar":
            if x.semantic_type not in {"categorical", "boolean"} or x.is_potential_identifier:
                raise AskError("incompatible_type", "A bar chart needs a categorical group column.")
            if x.unique_count > options.max_groups:
                raise AskError("group_limit", "This column exceeds the configured group limit.")
            if y is not None:
                numeric(y)
