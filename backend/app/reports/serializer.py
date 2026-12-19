"""Strict JSON boundary and deterministic content identity."""

import json
import math
from hashlib import sha256

from pydantic import BaseModel

from backend.app.reports.errors import ReportSerializationError
from backend.app.reports.models import Report

PROHIBITED_FIELDS = frozenset(
    {
        "storage_path",
        "filesystem_path",
        "database_url",
        "secret_key",
        "api_key",
        "access_token",
        "credentials",
        "password",
    }
)


def check_json(value: object) -> None:
    """Reject unsafe objects rather than silently stringify/drop them."""
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ReportSerializationError()
        return
    if type(value) is list:
        for item in value:
            check_json(item)
        return
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str or key.lower() in PROHIBITED_FIELDS:
                raise ReportSerializationError()
            check_json(item)
        return
    raise ReportSerializationError()


def safe_dump(model: BaseModel) -> str:
    try:
        data = model.model_dump(mode="json", warnings="error")
        check_json(data)
        return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (ValueError, TypeError, OverflowError) as exc:
        raise ReportSerializationError() from exc


def content_json(report: Report) -> str:
    data = json.loads(safe_dump(report))
    del data["generated_at"]
    del data["report_id"]
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )


def content_id(report: Report) -> str:
    return "report:" + sha256(content_json(report).encode("utf-8")).hexdigest()
