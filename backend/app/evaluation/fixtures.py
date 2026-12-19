"""Explicit cleaning inputs/plans/outputs and threshold fixture recipes."""

from typing import Any

import pandas as pd

from backend.app.cleaning.models import CleaningPlan
from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.evaluation.assertions import Recorder
from backend.app.evaluation.benchmarks import pipeline
from backend.app.evaluation.datasets import manifest


def decisions(artifacts: dict[str, dict[str, Any]], rec: Recorder) -> None:
    for i, case in enumerate(manifest("contracts")["decisions"]):
        name = case["dataset"]
        plan = artifacts[name]["cleaning_plan"]
        matches = [
            item
            for item in (*plan.actions, *plan.review_items, *plan.abstentions)
            if item.rule_id == case["rule"] and item.column_name == case["column"]
        ]
        rec.check("decision", name, f"{i}/present", 1, len(matches))
        if not matches:
            continue
        item = matches[0]
        for key, actual in dict(
            operation=item.operation_type.value if item.operation_type else None,
            decision=item.decision.value,
            priority=int(item.priority),
        ).items():
            rec.check("decision", name, f"{i}/{key}", case[key], actual)
        rec.check(
            "decision",
            name,
            f"{i}/reason",
            True,
            case["reason_contains"].casefold() in item.reason.casefold(),
        )
        evidence = {e.metric: e.value for e in item.evidence}
        rec.check(
            "decision",
            name,
            f"{i}/evidence",
            case["evidence"],
            {key: evidence.get(key) for key in case["evidence"]},
            1e-9,
        )
        rec.check("decision", name, f"{i}/explained", True, bool(item.reason and item.evidence))


def thresholds(rec: Recorder) -> None:
    for missing, severity in manifest("contracts")["quality_missing_boundaries"]:
        # Exactly 19.99/20.00/49.99/50.00%, not a rounded proxy for the boundary.
        data = pd.DataFrame(
            {"value": [float(i % 17) for i in range(10000 - missing)] + [None] * missing}
        )
        from uuid import UUID

        from backend.app.profiling.profiler import DatasetProfiler
        from backend.app.quality.engine import QualityEngine

        report = QualityEngine().evaluate(DatasetProfiler().profile(data, dataset_id=UUID(int=14)))
        issue = next(i for i in report.issues if i.id == "missing_values:column:value")
        rec.check("quality", "boundaries", str(missing), severity, issue.severity.value)
    for missing, decision in manifest("contracts")["cleaning_missing_boundaries"]:
        for kind in ("numeric", "categorical", "text"):
            values: list[Any] = (
                [float(i) + 0.5 for i in range(100 - missing)]
                if kind == "numeric"
                else ["A"] * (99 - missing) + ["B"]
                if kind == "categorical"
                else ["synthetic prose " * 10 + str(i) for i in range(100 - missing)]
            )
            data = pd.DataFrame({"value": values + [None] * missing, "record_id": range(100)})
            result = pipeline(data, f"boundary-{kind}-{missing}")["cleaning_plan"]
            items = [
                i
                for i in (*result.actions, *result.review_items, *result.abstentions)
                if i.rule_id == "missing"
            ]
            rec.check(
                "decision",
                "boundaries",
                f"{kind}/{missing}",
                "abstain" if kind == "text" else decision,
                items[0].decision.value if items else None,
            )


def execution(rec: Recorder) -> None:
    spec = manifest("cleaning")
    for case in spec["cases"]:
        data = pd.DataFrame(
            {k: pd.Series(v["values"], dtype=v["dtype"]) for k, v in case["input"].items()}
        )
        before = data.copy(deep=True)
        plan = CleaningPlan.model_validate({"operations": case["operations"]})
        output = CleaningPipeline().run(data, plan)
        cleaned = output.cleaned_dataframe
        for name, expected in case["expected"].items():
            actual = [None if pd.isna(v) else v for v in cleaned[name].tolist()]
            rec.check("cleaning", case["name"], f"{name}/values", expected["values"], actual, 1e-9)
            rec.check(
                "cleaning",
                case["name"],
                f"{name}/dtype",
                expected["dtype"],
                str(cleaned[name].dtype),
            )
        rec.check("cleaning", case["name"], "columns", list(case["expected"]), list(cleaned))
        rec.check("cleaning", case["name"], "original_unchanged", True, data.equals(before))
        rec.check(
            "cleaning",
            case["name"],
            "audit_order",
            [o["operation_id"] for o in case["operations"]],
            [a.operation_id for a in output.metadata.audit_log],
        )
        rec.check(
            "cleaning",
            case["name"],
            "rows_removed",
            case["rows_removed"],
            output.metadata.rows_removed,
        )
        rec.check(
            "cleaning",
            case["name"],
            "postconditions",
            True,
            output.metadata.validation_result.passed,
        )
