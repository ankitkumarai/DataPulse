"""Plotly validation and plain JSON serialization with escaped display text."""

import html
import json

import plotly.graph_objects as go  # type: ignore[import-untyped]
import plotly.io as pio  # type: ignore[import-untyped]
from pydantic import JsonValue, TypeAdapter

from backend.app.visualization.errors import VisualizationSerializationError


def label(value: str, limit: int) -> str:
    display = value if len(value) <= limit else value[: limit - 1] + "…"
    return html.escape(display, quote=True)


def plotly_json(
    trace: dict[str, object], title: str, layout: dict[str, object] | None = None
) -> dict[str, JsonValue]:
    try:
        # Precheck prevents Plotly from silently turning erroneous NaN into null.
        json.dumps(trace, allow_nan=False)
        figure = go.Figure(
            data=[trace],
            layout={
                "template": {},
                "title": {"text": title},
                "showlegend": False,
                **(layout or {}),
            },
        )
        result = TypeAdapter(dict[str, JsonValue]).validate_json(
            pio.to_json(figure, validate=True, remove_uids=True, engine="json")
        )
        json.dumps(result, allow_nan=False)
        return result
    except (ValueError, TypeError, OverflowError) as exc:
        raise VisualizationSerializationError() from exc
