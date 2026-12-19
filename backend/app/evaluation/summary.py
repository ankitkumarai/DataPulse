"""Task-specific metrics with denominators; no composite AI score."""

from typing import Any

from backend.app.evaluation.models import Case


def rate(cases: list[Case]) -> dict[str, Any]:
    return {
        "correct": sum(c.status == "pass" for c in cases),
        "total": len(cases),
        "accuracy": sum(c.status == "pass" for c in cases) / len(cases) if cases else None,
    }


def task_metrics(cases: list[Case]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for suffix in ("exact", "operation", "columns"):
        result["ask_intent_" + suffix] = rate(
            [c for c in cases if c.component == "ask_intent" and c.case_id.endswith("/" + suffix)]
        )
    for kind in ("numeric_accuracy", "table_accuracy"):
        selected = [c for c in cases if c.component == "ask_execution" and c.metric == kind]
        result["ask_" + kind] = {
            **rate(selected),
            "max_absolute_error": max(
                (c.absolute_error for c in selected if c.absolute_error is not None), default=None
            ),
            "max_relative_error": max(
                (c.relative_error for c in selected if c.relative_error is not None), default=None
            ),
        }
    result["ask_group_ordering"] = rate(
        [
            c
            for c in cases
            if c.component == "ask_execution"
            and c.metric == "table_accuracy"
            and ("group_" in c.case_id or "/salary/" in c.case_id)
        ]
    )
    result["unsupported_rejection"] = rate(
        [
            c
            for c in cases
            if c.component == "ask_abstention"
            and c.case_id.endswith("/status")
            and c.expected == "unsupported"
        ]
    )
    result["ambiguity_handling"] = rate(
        [
            c
            for c in cases
            if c.component == "ask_abstention"
            and c.case_id.endswith("/status")
            and c.expected == "clarification"
        ]
    )
    unsafe = [
        c
        for c in cases
        if c.component == "security"
        and c.dataset == "ask_sales"
        and c.case_id.endswith("/no_execution")
    ]
    result["unsafe_rejection"] = {
        **rate(unsafe),
        "false_accept_count": sum(c.status == "fail" for c in unsafe),
    }
    decisions = [c for c in cases if c.component == "decision" and c.case_id.endswith("/decision")]
    result["decisions"] = {
        "case_count": len(decisions),
        "expected_rates": {
            value: sum(c.expected == value for c in decisions) / len(decisions)
            if decisions
            else None
            for value in ("apply", "review", "abstain")
        },
        "observed_rates": {
            value: sum(c.actual == value for c in decisions) / len(decisions) if decisions else None
            for value in ("apply", "review", "abstain")
        },
        "false_apply": sum(c.actual == "apply" and c.expected != "apply" for c in decisions),
        "false_abstain": sum(c.actual == "abstain" and c.expected != "abstain" for c in decisions),
    }
    tp = fp = fn = 0
    for c in cases:
        if c.metric == "selection_accuracy":
            expected = {(x[0], tuple(x[1])) for x in c.expected}
            actual = {(x[0], tuple(x[1])) for x in c.actual}
            tp += len(expected & actual)
            fp += len(actual - expected)
            fn += len(expected - actual)
    result["chart_selection"] = {
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }
    result["isolation_failures"] = sum(
        c.status == "fail"
        for c in cases
        if c.component == "security" and "cross_dataset" in c.case_id
    )
    result["secret_leakage_failures"] = sum(
        c.status == "fail" for c in cases if c.case_id.endswith("/no_leak")
    )
    return result
