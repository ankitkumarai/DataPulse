"""Closed adapter for the exact static trace vocabulary emitted by Phase 7."""

import html
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from backend.app.export.errors import ExportError
from backend.app.visualization.models import ChartSpec, ChartType

Number = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-1e150, le=1e150)]
Text = Annotated[str, Field(strict=True, max_length=512)]


class StaticModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Title(StaticModel):
    text: Text = ""


class Axis(StaticModel):
    title: Title = Field(default_factory=Title)
    tickmode: Literal["array"] | None = None
    tickvals: list[Text] = Field(default_factory=list, max_length=100)
    ticktext: list[Text] = Field(default_factory=list, max_length=100)
    categoryorder: Literal["array"] | None = None
    categoryarray: list[Text] = Field(default_factory=list, max_length=100)


class ScatterTemplate(StaticModel):
    type: Literal["scatter"]


class TemplateData(StaticModel):
    scatter: list[ScatterTemplate] = Field(default_factory=list, max_length=1)


class Template(StaticModel):
    data: TemplateData = Field(default_factory=TemplateData)


class Layout(StaticModel):
    template: Template = Field(default_factory=Template)
    title: Title = Field(default_factory=Title)
    showlegend: bool = False
    xaxis: Axis = Field(default_factory=Axis)
    yaxis: Axis = Field(default_factory=Axis)
    bargap: Literal[0] | None = None


class Bar(StaticModel):
    type: Literal["bar"]
    x: list[Number | StrictStr] = Field(min_length=1, max_length=100)
    y: list[Number] = Field(min_length=1, max_length=100)
    width: list[Number] | None = Field(default=None, max_length=100)
    text: list[Text] = Field(default_factory=list, max_length=100)
    hovertemplate: Text = ""
    name: Text = ""


class Box(StaticModel):
    type: Literal["box"]
    q1: list[Number] = Field(min_length=1, max_length=1)
    median: list[Number] = Field(min_length=1, max_length=1)
    q3: list[Number] = Field(min_length=1, max_length=1)
    lowerfence: list[Number] = Field(min_length=1, max_length=1)
    upperfence: list[Number] = Field(min_length=1, max_length=1)
    boxpoints: Literal[False]
    name: Text


class Scatter(StaticModel):
    type: Literal["scatter"]
    mode: Literal["markers", "lines+markers"]
    x: list[Number | Text] = Field(min_length=1, max_length=10000)
    y: list[Number] = Field(min_length=1, max_length=10000)
    connectgaps: Literal[False]
    hovertemplate: Text = ""
    name: Text = ""
    fill: Literal["tozeroy"] | None = None


class Pie(StaticModel):
    type: Literal["pie"]
    labels: list[Text] = Field(min_length=2, max_length=10)
    values: list[Number] = Field(min_length=2, max_length=10)
    hole: Number
    sort: Literal[False]
    textinfo: Literal["label+percent"]
    hovertemplate: Text = ""
    name: Text = ""


class Heatmap(StaticModel):
    type: Literal["heatmap"]
    x: list[Text] = Field(min_length=3, max_length=30)
    y: list[Text] = Field(min_length=3, max_length=30)
    z: list[Annotated[list[Number | None], Field(min_length=3, max_length=30)]] = Field(
        min_length=3, max_length=30
    )
    zmin: Literal[-1]
    zmax: Literal[1]
    colorscale: list[tuple[float, str]] = Field(min_length=3, max_length=3)
    hoverongaps: Literal[False]
    hovertemplate: Text = ""
    name: Text = ""


class StaticSpec(StaticModel):
    data: list[Annotated[Bar | Box | Scatter | Pie | Heatmap, Field(discriminator="type")]] = Field(
        min_length=1, max_length=1
    )
    layout: Layout


def static_spec(chart: ChartSpec) -> StaticSpec:
    try:
        spec = StaticSpec.model_validate(chart.plotly_spec)
        trace = spec.data[0]
        if isinstance(trace, Pie):
            valid = (
                chart.chart_type in {ChartType.PIE, ChartType.DONUT}
                and len(trace.labels) == len(trace.values)
                and len(set(trace.labels)) == len(trace.labels)
                and all(v > 0 for v in trace.values)
                and trace.hole == (0.45 if chart.chart_type == ChartType.DONUT else 0)
            )
        elif isinstance(trace, Heatmap):
            valid = (
                chart.chart_type == ChartType.CORRELATION_HEATMAP
                and trace.x == trace.y
                and len(set(trace.x)) == len(trace.x)
                and len(trace.z) == len(trace.x)
                and all(len(row) == len(trace.x) for row in trace.z)
                and all(v is None or -1 <= v <= 1 for row in trace.z for v in row)
                and trace.colorscale == [(0, "#2166ac"), (0.5, "#f7f7f7"), (1, "#b2182b")]
                and spec.layout.xaxis.tickvals == trace.x
                and spec.layout.yaxis.tickvals == trace.y
                and len(spec.layout.xaxis.ticktext) == len(trace.x)
                and len(spec.layout.yaxis.ticktext) == len(trace.y)
            )
        elif isinstance(trace, Box):
            valid = chart.chart_type == ChartType.BOX and (
                trace.lowerfence[0]
                <= trace.q1[0]
                <= trace.median[0]
                <= trace.q3[0]
                <= trace.upperfence[0]
            )
        else:
            valid = len(trace.x) == len(trace.y)
            if isinstance(trace, Bar):
                if chart.chart_type == ChartType.HISTOGRAM:
                    valid = valid and all(isinstance(x, float) for x in trace.x)
                    valid = valid and trace.width is not None and len(trace.width) == len(trace.x)
                    valid = valid and all(w > 0 for w in trace.width or [])
                elif chart.chart_type in {ChartType.BAR, ChartType.MISSINGNESS}:
                    valid = valid and spec.layout.xaxis.tickvals == trace.x
                    valid = valid and len(spec.layout.xaxis.ticktext) == len(trace.x)
                    valid = valid and len(set(trace.x)) == len(trace.x)
                else:
                    valid = False
            elif chart.chart_type == ChartType.SCATTER:
                valid = valid and trace.mode == "markers" and trace.fill is None
                valid = valid and all(isinstance(x, float) for x in trace.x)
            elif chart.chart_type in {ChartType.LINE, ChartType.AREA}:
                valid = valid and trace.mode == "lines+markers"
                valid = valid and all(isinstance(x, str) for x in trace.x)
                valid = valid and trace.fill == (
                    "tozeroy" if chart.chart_type == ChartType.AREA else None
                )
            else:
                valid = False
        if not valid:
            raise ValueError("Unsupported static chart structure")
        return spec
    except (ValidationError, ValueError, TypeError) as exc:
        raise ExportError(
            "export_invalid_chart", "A chart cannot be rendered by the static exporter."
        ) from exc


def plain(value: str) -> str:
    # Phase 7 HTML-escapes labels. Decode as literal text, never as markup or TeX.
    return "".join(
        " " if unicodedata.category(c).startswith("C") else c for c in html.unescape(value)
    )


def safe_filename(name: str) -> str:
    value = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-_")[:64].rstrip("-_")
    # Prefix also avoids Windows reserved device basenames.
    return f"dataforge-ai-{value or 'dashboard'}.pdf"
