"""Replay without masking nonvolatile differences or UUID references."""

import hashlib
import json
from typing import Any

import pandas as pd
from pydantic import BaseModel

from backend.app.evaluation.assertions import Recorder
from backend.app.evaluation.benchmarks import pipeline
from backend.app.evaluation.datasets import frame

# Exact paths, not recursive removal of any field named 'id' or 'time'.
EXPECTED_VARIABLE = {"report": ("generated_at",), "dashboard": ("created_at", "updated_at")}


def canonical(artifact: Any, kind: str) -> str:
    if isinstance(artifact, pd.DataFrame):
        # JSON handles nonfinite input cells as null; include a lossless repr as well.
        value: Any = {
            "columns": list(artifact),
            "dtypes": [str(d) for d in artifact.dtypes],
            "index": list(artifact.index),
            "values": repr(artifact.to_dict("split")),
        }
    elif isinstance(artifact, BaseModel):
        value = artifact.model_dump(mode="json")
    else:
        value = dict(artifact)
    for key in EXPECTED_VARIABLE.get(kind, ()):
        value.pop(key, None)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def replay(
    name: str, spec: dict[str, Any], original: dict[str, Any], rec: Recorder, repeats: int = 3
) -> None:
    for repeat in range(1, repeats):
        later = pipeline(frame(spec), name)
        for key, value in original.items():
            expected = hashlib.sha256(canonical(value, key).encode()).hexdigest()
            actual = hashlib.sha256(canonical(later[key], key).encode()).hexdigest()
            rec.check(
                "determinism",
                name,
                f"{key}/{repeat}",
                expected,
                actual,
                metric="structurally_identical"
                if key in EXPECTED_VARIABLE
                else "byte_identical_canonical_json",
            )
