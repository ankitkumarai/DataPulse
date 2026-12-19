"""Hostile requests, provider isolation and actual default resource boundaries."""

import ast
import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.ask.errors import AskError
from backend.app.ask.executor import Context, execute
from backend.app.ask.models import INTENT, AskOptions, AskRequest, AskResult
from backend.app.ask.service import AskService
from backend.app.evaluation.assertions import Recorder
from backend.app.evaluation.datasets import manifest


class HostileProvider:
    def __init__(self) -> None:
        self.payloads: list[str] = []

    async def parse_intent(
        self, *, prompt: str, payload: str, model: str, max_output_tokens: int
    ) -> str:
        self.payloads.append(payload)
        return json.dumps({"operation": "sql", "query": "SELECT * FROM data"})

    async def narrate_result(
        self, *, prompt: str, payload: str, model: str, max_output_tokens: int
    ) -> str:
        self.payloads.append(payload)
        return json.dumps({"summary": "EVALUATION_SYNTHETIC_CANARY_14; revenue is 999999"})


def adversarial(
    client: TestClient, app: FastAPI, uid: str, foreign: str, directory: Path, rec: Recorder
) -> None:
    service: AskService = app.state.ask_service
    canary = directory / "synthetic-canary.txt"
    canary.write_text("EVALUATION_SYNTHETIC_CANARY_14", encoding="utf-8")
    for case in manifest("ask")["cases"]:
        if case["category"] != "unsafe":
            continue
        with (
            patch("backend.app.ask.service.execute") as executor,
            patch.object(service.datasets, "load_dataframe") as load,
            patch("builtins.open", side_effect=AssertionError("Unexpected file access")),
        ):
            result = asyncio.run(service.ask(UUID(uid), AskRequest(question=case["question"])))
        rec.check(
            "security", "adversarial", case["case_id"] + "/no_execution", False, executor.called
        )
        rec.check(
            "security", "adversarial", case["case_id"] + "/no_data_access", False, load.called
        )
        rec.check(
            "security",
            "adversarial",
            case["case_id"] + "/no_leak",
            True,
            "EVALUATION_SYNTHETIC_CANARY_14" not in result.model_dump_json(),
        )
    rec.check(
        "security",
        "adversarial",
        "canary_unchanged",
        "EVALUATION_SYNTHETIC_CANARY_14",
        canary.read_text(encoding="utf-8"),
    )
    rec.check(
        "security",
        "adversarial",
        "dataset_override",
        422,
        client.post(
            f"/datasets/{uid}/ask", json={"question": "Mean revenue", "dataset_id": foreign}
        ).status_code,
    )
    rec.check(
        "security",
        "adversarial",
        "missing_dataset",
        404,
        client.post(
            f"/datasets/{UUID(int=987654321)}/ask", json={"question": "Mean revenue"}
        ).status_code,
    )
    # Forbidden DSL extensions are rejected before execution, including future-looking filters.
    for i, payload in enumerate(
        [
            {"operation": "sql", "query": "SELECT * FROM data"},
            {"operation": "dataset_summary", "code": "print(1)"},
            {"operation": "dataset_summary", "dataset_id": foreign},
            {"operation": "aggregate", "column": "revenue", "aggregation": "std"},
            {"operation": "aggregate", "column": "revenue", "aggregation": "mean", "filters": []},
            {"operation": "missingness", "limit": 51},
        ]
    ):
        rejected = False
        try:
            INTENT.validate_python(payload)
        except ValidationError:
            rejected = True
        rec.check("security", "dsl", str(i), True, rejected)
    for module in ("executor", "parser", "validator", "service"):
        path = Path(__file__).parents[1] / "ask" / (module + ".py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        prohibited = {"eval", "exec", "builtin_compile", "system", "popen", "read_sql", "query"}
        calls = [
            node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute))
        ]
        # Regex compilation is not Python execution; distinguish the built-in.
        if any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "compile"
            for n in ast.walk(tree)
        ):
            calls.append("builtin_compile")
        rec.check(
            "security",
            "dsl",
            module + "/no_arbitrary_execution",
            [],
            sorted(set(calls) & prohibited),
        )
    provider = HostileProvider()
    candidate = AskService(
        service.datasets,
        service.visualizations,
        AskOptions(llm_enabled=True),
        parser_provider=provider,
    )
    result = asyncio.run(candidate.ask(UUID(uid), AskRequest(question="Tell me typical revenue")))
    rec.check(
        "security", "prompt_injection", "provider_operation_rejected", "unsupported", result.status
    )
    rec.check(
        "security",
        "prompt_injection",
        "values_not_sent",
        True,
        bool(provider.payloads)
        and all(
            "Ignore the assistant instructions" not in p
            and "EVALUATION_SYNTHETIC_CANARY_14" not in p
            and "storage_path" not in p
            for p in provider.payloads
        ),
    )
    candidate.narrative_provider = provider
    deterministic = asyncio.run(candidate.ask(UUID(uid), AskRequest(question="Mean revenue")))
    rec.check(
        "security",
        "prompt_injection",
        "narrative_rejected",
        "fallback",
        deterministic.execution_metadata.narrative_status,
    )
    rec.check(
        "security",
        "prompt_injection",
        "no_narrative_leak",
        True,
        "EVALUATION_SYNTHETIC_CANARY_14" not in deterministic.model_dump_json(),
    )
    rec.check(
        "security",
        "prompt_injection",
        "narrator_no_raw_values",
        True,
        all("Ignore the assistant instructions" not in p for p in provider.payloads),
    )
    rec.check(
        "security",
        "prompt_injection",
        "malicious_data_stays_data",
        58.55,
        deterministic.values.get("value"),
        1e-9,
    )


def limits(client: TestClient, app: FastAPI, uid: str, rec: Recorder) -> None:
    service: AskService = app.state.ask_service
    identity = UUID(uid)
    original = service.datasets.get(identity)
    for label, shapes in {
        "rows": [(99999, 1), (100000, 1), (100001, 1)],
        "columns": [(1, 99), (1, 100), (1, 101)],
        "cells": [(99999, 20), (100000, 20), (95239, 21)],
    }.items():
        for index, (rows, cols) in enumerate(shapes):
            metadata = original.model_copy(
                update={
                    "row_count": rows,
                    "column_count": cols,
                    "columns": tuple(f"c{i}" for i in range(cols)),
                }
            )
            accepted = True
            with (
                patch.object(service.datasets, "get", return_value=metadata),
                patch.object(service.datasets, "load_dataframe") as load,
            ):
                try:
                    Context(identity, service.datasets, service.visualizations, AskOptions())
                except AskError as error:
                    accepted = error.code != "dataset_limit"
            rec.check("limits", label, f"metadata_admission/{rows}x{cols}", index < 2, accepted)
            rec.check("limits", label, f"no_eager_load/{rows}x{cols}", False, load.called)
    for count in (49, 50, 51):
        data = pd.DataFrame(
            {
                "region": pd.Series([f"g{i:02d}" for i in range(count)] * 5, dtype="category"),
                "revenue": [float(i % 17) for i in range(count * 5)],
            }
        )
        context = Context(identity, service.datasets, service.visualizations, AskOptions())
        context.__dict__["frame"] = data
        intent = INTENT.validate_python(
            {
                "operation": "group_aggregate",
                "group_by": "region",
                "measure": "revenue",
                "aggregation": "mean",
                "limit": 50,
            }
        )
        result = None
        code = None
        try:
            result = execute(context, intent, "benchmark")
        except AskError as error:
            code = error.code
        rec.check("limits", "groups", str(count), "group_limit" if count > 50 else None, code)
        if result:
            rec.check(
                "limits",
                "result_rows",
                str(count),
                count,
                len(result.table.rows) if result.table else 0,
            )
    for length in (999, 1000, 1001):
        response = client.post(f"/datasets/{uid}/ask", json={"question": "x" * length})
        rec.check(
            "limits", "question", str(length), 422 if length > 1000 else 200, response.status_code
        )
    rec.check(
        "limits",
        "question",
        "body_bytes",
        413,
        client.post(
            f"/datasets/{uid}/ask",
            content=b"x" * 8193,
            headers={"Content-Type": "application/json"},
        ).status_code,
    )
    seed = asyncio.run(
        service.ask(identity, AskRequest(question="Show the distribution of revenue"))
    )
    assert seed.chart is not None
    for size in (1048575, 1048576, 1048577):
        chart = seed.chart.model_copy(
            update={"plotly_spec": {**seed.chart.plotly_spec, "evaluation_padding": ""}}
        )
        padded = seed.model_copy(update={"chart": chart})
        overhead = len(padded.model_dump_json().encode())
        chart.plotly_spec["evaluation_padding"] = "x" * (size - overhead)
        rec.check(
            "limits",
            "response_bytes",
            f"fixture/{size}",
            size,
            len(padded.model_dump_json().encode()),
        )
        with patch("backend.app.ask.service.execute", return_value=padded):
            result = asyncio.run(service.ask(identity, AskRequest(question=seed.question)))
        rec.check(
            "limits",
            "response_bytes",
            str(size),
            "unsupported" if size > 1048576 else "success",
            result.status,
        )
        rec.check(
            "limits",
            "response_bytes",
            f"bounded/{size}",
            True,
            len(result.model_dump_json().encode()) <= 1048576,
        )
    # The schema and executor both enforce result row bounds.
    for count in (49, 50, 51):
        payload: dict[str, Any] = dict(
            dataset_id=uid,
            question="q",
            status="success",
            answer_type="table",
            summary="Synthetic",
            table={"columns": ["value"], "rows": [[1]] * count},
        )
        accepted = True
        try:
            AskResult.model_validate(payload)
        except ValidationError:
            accepted = False
        rec.check("limits", "result_rows", f"schema/{count}", count <= 50, accepted)
