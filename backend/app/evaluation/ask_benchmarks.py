"""Grammar/intent and execution are independently scored; prose is never an oracle."""

from collections import Counter
from typing import Any

from fastapi.testclient import TestClient

from backend.app.ask.parser import parse
from backend.app.evaluation.assertions import Recorder
from backend.app.evaluation.datasets import corpus, manifest


def questions(client: TestClient, uid: str, columns: tuple[str, ...], rec: Recorder) -> None:
    category_values = {
        name: tuple(dict.fromkeys(str(value) for value in details["values"] if value is not None))
        for name, details in corpus()["ask_sales"]["columns"].items()
        if details["semantic_type"] in {"categorical", "boolean", "text"}
    }
    for case in manifest("ask")["cases"]:
        name = case["case_id"]
        expected = case["expected_intent"]
        parsed = parse(case["question"], columns, categories=category_values)
        if expected is not None:
            intent = parsed.intent.model_dump(mode="json") if parsed.intent else None
            rec.check("ask_intent", "ask_sales", name + "/exact", expected, intent)
            rec.check(
                "ask_intent",
                "ask_sales",
                name + "/operation",
                case["expected_operation"],
                intent.get("operation") if intent else None,
            )
            fields = ("column", "measure", "group_by", "column_a", "column_b", "columns")
            rec.check(
                "ask_intent",
                "ask_sales",
                name + "/columns",
                {k: expected[k] for k in fields if k in expected},
                {k: intent[k] for k in fields if intent and k in intent},
            )
        response = client.post(f"/datasets/{uid}/ask", json={"question": case["question"]})
        result = response.json()
        component = "ask_execution" if expected is not None else "ask_abstention"
        rec.check(component, "ask_sales", name + "/http", 200, response.status_code)
        rec.check(
            component, "ask_sales", name + "/status", case["expected_status"], result.get("status")
        )
        rec.check(
            component,
            "ask_sales",
            name + "/answer_type",
            case["expected_answer_type"],
            result.get("answer_type"),
        )
        if expected is None:
            rec.check(
                "security" if case["category"] == "unsafe" else component,
                "ask_sales",
                name + "/no_execution",
                True,
                not result.get("values") and not result.get("chart") and not result.get("evidence"),
            )
            continue
        rec.check(
            component,
            "ask_sales",
            name + "/evidence_scope",
            True,
            bool(result.get("evidence"))
            and all(e["dataset_id"] == uid for e in result["evidence"]),
        )
        truth = case["expected_result"]
        if truth:
            for key, value in truth.items():
                actual: Any = None
                if key == "rows" and isinstance(value, list):
                    actual = (result.get("table") or {}).get("rows")
                elif key == "first_row":
                    actual = ((result.get("table") or {}).get("rows") or [None])[0]
                elif key == "chart_type":
                    actual = (result.get("chart") or {}).get("chart_type")
                elif key == "finding_types":
                    actual = dict(
                        Counter(row[0] for row in (result.get("table") or {}).get("rows", []))
                    )
                else:
                    actual = result.get("values", {}).get(key)
                rec.check(
                    component,
                    "ask_sales",
                    name + "/result/" + key,
                    value,
                    actual,
                    1e-9,
                    "table_accuracy"
                    if isinstance(value, list)
                    else "numeric_accuracy"
                    if isinstance(value, (int, float))
                    else "exact_result",
                )
        repeated = client.post(f"/datasets/{uid}/ask", json={"question": case["question"]}).json()
        rec.check(
            "determinism",
            "ask_sales",
            name,
            True,
            result == repeated,
            metric="structurally_identical",
        )
