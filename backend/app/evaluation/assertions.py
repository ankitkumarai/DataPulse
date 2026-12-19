"""Independent comparisons that retain failures rather than stopping at the first."""

import math
from typing import Any

from backend.app.evaluation.models import Case

FAILURES = {
    "profiling": "profiling_error",
    "quality": "quality_error",
    "decision": "cleaning_error",
    "cleaning": "cleaning_error",
    "eda": "eda_error",
    "visualization": "visualization_error",
    "insights": "insight_error",
    "report": "report_consistency_error",
    "dashboard": "dashboard_error",
    "pdf": "pdf_export_error",
    "ask_intent": "ask_intent_error",
    "ask_execution": "ask_execution_error",
    "ask_abstention": "ask_abstention_error",
    "security": "security_error",
    "limits": "security_error",
    "performance": "performance_regression",
    "determinism": "determinism_error",
}


class ComponentFailure(RuntimeError):
    def __init__(self, component: str, error: Exception) -> None:
        self.component = component
        super().__init__(f"{type(error).__name__}: {error}")


def json_value(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return {"nonfinite": str(value)}
    if isinstance(value, (tuple, list)):
        return [json_value(v) for v in value]
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    return value


def equivalent(expected: Any, actual: Any, tolerance: float) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(expected) is type(actual) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return math.isfinite(actual) and math.isclose(
            expected, actual, rel_tol=tolerance, abs_tol=tolerance
        )
    if isinstance(expected, dict) and isinstance(actual, dict):
        return expected.keys() == actual.keys() and all(
            equivalent(value, actual[key], tolerance) for key, value in expected.items()
        )
    if isinstance(expected, (tuple, list)) and isinstance(actual, (tuple, list)):
        return len(expected) == len(actual) and all(
            equivalent(a, b, tolerance) for a, b in zip(expected, actual, strict=True)
        )
    return type(expected) is type(actual) and expected == actual


class Recorder:
    def __init__(self) -> None:
        self.cases: list[Case] = []

    def check(
        self,
        component: str,
        dataset: str,
        name: str,
        expected: Any,
        actual: Any,
        tolerance: float = 0,
        metric: str = "exact",
    ) -> None:
        passed = equivalent(expected, actual, tolerance)
        numeric = (
            isinstance(expected, (float, int))
            and not isinstance(expected, bool)
            and isinstance(actual, (float, int))
            and not isinstance(actual, bool)
        )
        error = (
            abs(expected - actual)
            if numeric and math.isfinite(expected) and math.isfinite(actual)
            else None
        )
        self.cases.append(
            Case(
                case_id=f"{component}/{dataset}/{name}",
                component=component,
                dataset=dataset,
                status="pass" if passed else "fail",
                expected=json_value(expected),
                actual=json_value(actual),
                metric=metric,
                tolerance=tolerance,
                absolute_error=error,
                relative_error=error / abs(expected) if error is not None and expected else None,
                error=None if passed else "Observed result differs from the independent contract.",
                failure_class=None if passed else FAILURES[component],
            )
        )

    def exception(self, component: str, dataset: str, error: Exception) -> None:
        if isinstance(error, ComponentFailure):
            component = error.component
        self.cases.append(
            Case(
                case_id=f"{component}/{dataset}/exception",
                component=component,
                dataset=dataset,
                status="fail",
                error=f"{type(error).__name__}: {error}",
                failure_class=FAILURES[component],
            )
        )
