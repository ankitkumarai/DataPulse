"""Load inspectable typed synthetic fixtures, with no network or user data."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[3] / "docs" / "evaluation"


def manifest(name: str) -> Any:
    return json.loads((ROOT / "manifests" / f"{name}.json").read_text(encoding="utf-8"))


def corpus() -> dict[str, Any]:
    return dict(manifest("corpus")["datasets"])


def frame(spec: dict[str, Any]) -> pd.DataFrame:
    result = {}
    for name, column in spec["columns"].items():
        values = [float(v["nonfinite"]) if isinstance(v, dict) else v for v in column["values"]]
        result[name] = pd.Series(values, dtype=column["dtype"])
    return pd.DataFrame(result)


def digest() -> str:
    value = hashlib.sha256()
    for path in sorted((ROOT / "manifests").glob("*.json")):
        value.update(path.name.encode())
        value.update(path.read_bytes())
    return value.hexdigest()
