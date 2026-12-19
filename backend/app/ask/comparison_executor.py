"""Read-only subgroup comparisons with explicit denominators and full-precision ranking."""

import math
from collections import defaultdict
from collections.abc import Callable
from uuid import UUID

import pandas as pd

from backend.app.ask.chart_builder import numeric_series
from backend.app.ask.errors import AskError
from backend.app.ask.models import AskOptions, ComparisonIntent


def compare(
    frame: pd.DataFrame,
    intent: ComparisonIntent,
    uid: UUID,
    options: AskOptions,
    equality_mask: Callable,
    aggregation: Callable,
) -> dict:
    mask = equality_mask(frame, intent.conditions)
    for condition in intent.numeric_conditions:
        numeric = numeric_series(frame[condition.column])
        mask &= getattr(numeric, condition.comparison)(condition.value).fillna(False)
    selected = frame.loc[mask]
    warnings = [
        "These are observed differences in this dataset, not predictions or causal effects."
    ]
    values = {}
    headings = ()
    rows = []
    positive = negative = pd.Series(False, index=selected.index, dtype=bool)
    if intent.event_column:
        outcome = selected[intent.event_column].astype("string").str.strip().str.casefold()
        positive = outcome.eq(intent.event_value.strip().casefold()).fillna(False)
        negative = outcome.eq(intent.other_value.strip().casefold()).fillna(False)
        observed = set(frame[intent.event_column].dropna().astype(str).str.strip().str.casefold())
        outcomes = {intent.event_value.casefold(), intent.other_value.casefold()}
        binary_pairs = [
            {"yes", "no"},
            {"true", "false"},
            {"1", "0"},
            {"purchased", "not purchased"},
            {"active", "inactive"},
        ]
        if not outcomes <= observed and not (
            outcomes in binary_pairs and bool(outcomes & observed)
        ):
            raise AskError("unknown_value", "The requested outcome values are unavailable.")
    group_labels = {}
    grouped = None
    if intent.group_by:
        raw = selected[intent.group_by].astype("string").str.strip()
        grouped = raw.str.casefold()
        for value in raw.dropna():
            group_labels.setdefault(value.casefold(), value)
        if intent.groups:
            requested = [value.casefold() for value in intent.groups]
            if any(key not in group_labels for key in requested):
                raise AskError("unknown_value", "One comparison group has no matching rows.")
            group_labels = {key: group_labels[key] for key in requested}
        if len(group_labels) > options.max_groups:
            raise AskError("group_limit", "There are too many groups for this comparison.")
        if grouped.isna().any():
            warnings.append("Rows with missing group labels are excluded from group comparisons.")
    valid = len(selected)
    if intent.mode in {"rate", "cohort_count"}:
        count = int(positive.sum())
        denominator = int((positive | negative).sum())
        rate = count / denominator * 100 if denominator else None
        values = {"count": count, "cohort_rows": len(selected), "denominator": denominator}
        summary = f"{count} records match the requested conditions."
        if intent.mode == "rate":
            values["percentage"] = rate
            summary = (
                (
                    f"{rate:.2f}% — {count} out of {denominator} in the requested subgroup "
                    f"have {intent.event_column} = {intent.event_value}."
                )
                if rate is not None
                else "The subgroup has no known outcomes; its rate is unavailable."
            )
        if denominator != len(selected):
            warnings.append(
                "Missing or unrecognized outcomes are excluded from the rate denominator."
            )
    elif intent.mode in {"group_mean", "mean_difference"}:
        headings = (intent.group_by, f"average_{intent.measure}", "valid_observations")
        rows = [
            (
                label,
                *aggregation(selected.loc[grouped.eq(key).fillna(False), intent.measure], "mean"),
            )
            for key, label in group_labels.items()
        ]
        valid = sum(row[2] for row in rows)
        available = [row for row in rows if row[1] is not None]
        if intent.mode == "mean_difference":
            if len(rows) != 2:
                raise AskError("invalid_intent", "Select exactly two groups for a difference.")
            difference = rows[0][1] - rows[1][1] if len(available) == 2 else None
            if difference is not None and not math.isfinite(difference):
                difference = None
            values = {
                "first_average": rows[0][1],
                "second_average": rows[1][1],
                "difference": difference,
            }
            detail = "; ".join(
                f"{row[0]}: {row[1]:.2f}" if row[1] is not None else f"{row[0]}: unavailable"
                for row in rows
            )
            summary = f"Average {intent.measure} — {detail}. "
            summary += (
                f"Difference (first minus second): {difference:.2f}."
                if difference is not None
                else "Difference unavailable because a group has no finite values."
            )
        else:
            rows.sort(
                key=lambda row: (
                    row[1] is None,
                    (-1 if intent.direction == "highest" else 1) * (row[1] or 0),
                    row[0],
                )
            )
            if available:
                best = rows[0][1]
                winners = [row[0] for row in rows if row[1] == best]
                summary = (
                    f"{', '.join(winners)} has the {intent.direction} "
                    f"average {intent.measure}: {best:.2f}. "
                )
                summary += (
                    "; ".join(f"{row[0]}: {row[1]:.2f}" for row in rows[:10] if row[1] is not None)
                    + "."
                )
            else:
                summary = "No groups have finite values for this comparison."
    else:
        for key, label in group_labels.items():
            group_mask = grouped.eq(key).fillna(False)
            count = int((positive & group_mask).sum())
            no = int((negative & group_mask).sum())
            total = int(group_mask.sum())
            denominator = count + no
            rate = count / denominator * 100 if denominator else None
            rows.append((label, count, no, total, rate))
        if intent.mode == "breakdown":
            headings = (
                intent.group_by,
                intent.event_value,
                intent.other_value,
                "unknown_outcome",
                "total",
            )
            rows = [(label, yes, no, total - yes - no, total) for label, yes, no, total, _ in rows]
            if not any(row[3] for row in rows):
                headings = (intent.group_by, intent.event_value, intent.other_value, "total")
                rows = [(row[0], row[1], row[2], row[4]) for row in rows]
            summary = f"Breakdown by {intent.group_by} and {intent.event_column}, including totals."
        elif intent.mode == "tied_counts":
            buckets = defaultdict(list)
            for row in rows:
                buckets[row[1]].append(row[0])
            ties = {count: labels for count, labels in buckets.items() if len(labels) > 1}
            headings = (intent.group_by, "matching_count")
            rows = [
                (label, count)
                for count, labels in sorted(ties.items(), reverse=True)
                for label in labels
            ]
            summary = (
                "; ".join(f"{', '.join(labels)}: {count} each" for count, labels in ties.items())
                or "No categories have the same matching count."
            )
        else:
            headings = (intent.group_by, "matching_count", "denominator", "percentage")
            rows = [(label, yes, yes + no, rate) for label, yes, no, _, rate in rows]
            if intent.groups:
                a, b = rows
                if a[3] is None or b[3] is None:
                    summary = (
                        "A comparison rate is unavailable because a group has no known outcomes."
                    )
                else:
                    delta = a[3] - b[3]
                    answer = (
                        "Equal rates"
                        if delta == 0
                        else "Yes"
                        if (delta > 0) == (intent.direction == "highest")
                        else "No"
                    )
                    values = {"difference_percentage_points": delta}
                    summary = (
                        f"{answer}. {a[0]}: {a[3]:.2f}% ({a[1]} out of {a[2]}); "
                        f"{b[0]}: {b[3]:.2f}% ({b[1]} out of {b[2]}). "
                        f"Difference: {delta:.2f} percentage points."
                    )
            else:
                rows.sort(
                    key=lambda row: (
                        row[3] is None,
                        (-1 if intent.direction == "highest" else 1) * (row[3] or 0),
                        row[0],
                    )
                )
                if rows and rows[0][3] is not None:
                    best = rows[0][3]
                    winners = [row for row in rows if row[3] == best]
                    summary = (
                        f"{', '.join(row[0] for row in winners)} has the "
                        f"{intent.direction} observed rate: {best:.2f}%. "
                    )
                    summary += (
                        "; ".join(f"{row[0]}: {row[1]} out of {row[2]}" for row in winners[:10])
                        + "."
                    )
                else:
                    summary = "No groups have known outcomes; rates are unavailable."
            warnings.append(
                "Each rate uses only known outcomes within that group as its denominator."
            )
    truncated = len(rows) > options.max_result_rows
    if truncated:
        warnings.append("The table is truncated to the configured result limit.")
    if len(summary) > 1900:
        summary = summary[:1850] + "… See the table for the remaining groups."
    referenced = [intent.group_by, intent.measure, intent.event_column]
    referenced += [c.column for c in (*intent.conditions, *intent.numeric_conditions)]
    return {
        "summary": summary,
        "values": values,
        "answer_type": "table" if headings else "scalar",
        "table": {"columns": headings, "rows": rows[: options.max_result_rows]}
        if headings
        else None,
        "warnings": warnings,
        "evidence": [
            {
                "source": "dataset_computation",
                "dataset_id": uid,
                "columns": tuple(dict.fromkeys(c for c in referenced if c)),
                "operation": intent.mode,
                "description": (
                    "Exact read-only subgroup calculation on original rows. "
                    "Numeric comparisons are strict unless at least/at most was requested. "
                    "Averages exclude missing and nonfinite values; "
                    "rate denominators exclude unknown outcomes."
                ),
                "valid_observations": valid,
                "artifact_version": "phase13-v1",
            }
        ],
        "execution_metadata": {"truncated": truncated},
    }
