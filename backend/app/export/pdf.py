"""Deterministic A4 layout and bounded, vector PDF composition without a browser."""

from collections.abc import Buffer
from datetime import datetime
from io import BytesIO
from time import monotonic
from typing import Literal, Protocol
from uuid import UUID

import matplotlib as mpl
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch

from backend.app.dashboard.models import DashboardWidget
from backend.app.export.errors import ExportError
from backend.app.export.models import ExportOptions, Placement
from backend.app.export.renderer import categories, draw_chart, lines, text, wide
from backend.app.export.validators import StaticSpec, plain
from backend.app.visualization.models import ChartSpec

PAGE_WIDTH, PAGE_HEIGHT = 595.28, 841.89
MARGIN, GAP, FOOTER = 36.0, 18.0, 46.0
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN


class PdfPresentation(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def dataset_id(self) -> UUID: ...

    @property
    def version(self) -> int: ...

    @property
    def widgets(self) -> tuple[DashboardWidget, ...]: ...


class LimitedBuffer(BytesIO):
    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    def write(self, data: Buffer, /) -> int:
        if self.tell() + memoryview(data).nbytes > self.limit:
            raise ExportError(
                "export_size_limit", "The PDF exceeds the configured file size limit."
            )
        return super().write(data)


def first_top(dashboard: PdfPresentation, dataset_name: str) -> float:
    return (
        118
        + len(lines(dashboard.name, 48)) * 19
        + len(lines(dataset_name, 90)) * 11
        + (len(lines(dashboard.description, 92)) * 11 + 12 if dashboard.description else 0)
    )


def continuation_top(dashboard: PdfPresentation) -> float:
    return max(100, 70 + len(lines(dashboard.name, 70)) * 13)


def caption(chart: ChartSpec, spec: StaticSpec) -> str:
    notes = [chart.description, *chart.warnings]
    if wide(spec):
        notes.append("Bars are horizontal in this static export to keep category labels readable.")
    return " ".join(notes)


def panel_height(
    widget: DashboardWidget, chart: ChartSpec, spec: StaticSpec, width: float
) -> float:
    half = width < CONTENT_WIDTH - 1
    plot = max(170.0, min(300.0, widget.height * 36.0))
    if wide(spec):
        plot = max(plot, sum(max(1, len(lines(value, 26))) for value in categories(spec)) * 12.0)
    title_height = len(lines(plain(widget.title or chart.title), 38 if half else 84)) * 11.0 + 18
    notes_height = len(lines(caption(chart, spec), 52 if half else 110)) * 8.5 + 14
    return title_height + plot + 64 + notes_height


def plan(
    dashboard: PdfPresentation,
    charts: dict[str, ChartSpec],
    specs: dict[str, StaticSpec],
    dataset_name: str,
    options: ExportOptions,
) -> tuple[tuple[Placement, ...], int]:
    widgets = sorted(dashboard.widgets, key=lambda w: (w.y, w.x, w.chart_id))
    placements: list[Placement] = []
    page, top, index = 0, first_top(dashboard, dataset_name), 0
    if top > PAGE_HEIGHT - FOOTER - 80:
        raise ExportError(
            "export_readability_limit",
            "Dashboard metadata is too long for the PDF page. Shorten the description.",
        )
    while index < len(widgets):
        first = widgets[index]
        pair = index + 1 < len(widgets)
        second = widgets[index + 1] if pair else first
        pair = (
            pair
            and first.y == second.y
            and first.x + first.width <= 6
            and second.x >= 6
            and second.width <= 6
            and not wide(specs[first.chart_id])
            and not wide(specs[second.chart_id])
        )
        row = [first, second] if pair else [first]
        width = (CONTENT_WIDTH - GAP) / 2 if pair else CONTENT_WIDTH
        heights = [panel_height(w, charts[w.chart_id], specs[w.chart_id], width) for w in row]
        height = max(heights)
        if height > PAGE_HEIGHT - FOOTER - continuation_top(dashboard):
            raise ExportError(
                "export_readability_limit",
                "A chart has too many labels or notes for a readable PDF page.",
            )
        if top + height > PAGE_HEIGHT - FOOTER:
            page += 1
            top = continuation_top(dashboard)
        if page + 1 > options.max_pages:
            raise ExportError(
                "export_page_limit", "The dashboard exceeds the configured PDF page limit."
            )
        for column, widget in enumerate(row):
            placements.append(
                Placement(
                    widget.widget_id,
                    charts[widget.chart_id],
                    page,
                    MARGIN + column * (width + GAP),
                    top,
                    width,
                    height,
                    title=widget.title,
                    border_color=widget.border_color,
                    background_color=widget.background_color,
                    colors=widget.colors,
                )
            )
        top += height + GAP
        index += len(row)
    return tuple(placements), page + 1


def put(
    figure: Figure,
    x: float,
    top: float,
    value: str,
    size: float = 9,
    color: str = "#29423d",
    weight: str = "normal",
) -> None:
    figure.text(
        x / PAGE_WIDTH,
        1 - top / PAGE_HEIGHT,
        text(value),
        fontsize=size,
        color=color,
        fontweight=weight,
        va="top",
        parse_math=False,
    )


def compose(
    dashboard: PdfPresentation,
    dataset_name: str,
    generated_at: datetime,
    placements: tuple[Placement, ...],
    page_count: int,
    specs: dict[str, StaticSpec],
    options: ExportOptions,
    deadline: float,
    document_kind: Literal["dashboard", "visualizations"] = "dashboard",
) -> bytes:
    with LimitedBuffer(options.max_file_size_mb * 1024 * 1024) as buffer:
        with mpl.rc_context(
            {
                "font.family": "DejaVu Sans",
                "text.usetex": False,
                "text.parse_math": False,
                "pdf.fonttype": 42,
                "path.simplify": False,
            }
        ):
            with PdfPages(
                buffer,
                metadata={
                    "Title": text(dashboard.name),
                    "Author": "DataForge-AI",
                    "Creator": f"DataForge-AI {document_kind.title()} PDF Export",
                    "CreationDate": generated_at,
                    "ModDate": None,
                },
            ) as document:
                for page in range(page_count):
                    if monotonic() > deadline:
                        raise ExportError(
                            "export_timeout",
                            "PDF generation took too long. Try a smaller dashboard.",
                            503,
                        )
                    figure = Figure(
                        figsize=(PAGE_WIDTH / 72, PAGE_HEIGHT / 72), dpi=100, facecolor="white"
                    )
                    try:
                        put(figure, MARGIN, 27, "DataForge-AI", 11, "#146e61", "bold")
                        if page == 0:
                            top = 50.0
                            for line in lines(dashboard.name, 48):
                                put(figure, MARGIN, top, line, 17, weight="bold")
                                top += 19
                            top += 9
                            for line in lines(dataset_name, 90):
                                put(figure, MARGIN, top, line)
                                top += 11
                            put(figure, MARGIN, top + 2, f"Dataset: {dashboard.dataset_id}", 7.5)
                            top += 19
                            details = f"{len(dashboard.widgets)} charts"
                            if document_kind == "dashboard":
                                details += f"  |  Saved version {dashboard.version}"
                            details += f"  |  {generated_at:%Y-%m-%d %H:%M UTC}"
                            put(figure, MARGIN, top, details, 8)
                            top += 20
                            if dashboard.description:
                                for line in lines(dashboard.description, 92):
                                    put(figure, MARGIN, top, line, 8)
                                    top += 11
                        else:
                            for offset, line in enumerate(lines(dashboard.name, 70)):
                                put(figure, MARGIN, 50 + offset * 13, line, 11, weight="bold")
                        if not dashboard.widgets:
                            put(
                                figure,
                                MARGIN,
                                first_top(dashboard, dataset_name) + 25,
                                "This dashboard contains no charts.",
                                12,
                            )
                        for item in (p for p in placements if p.page == page):
                            if monotonic() > deadline:
                                raise ExportError(
                                    "export_timeout",
                                    "PDF generation took too long. Try a smaller dashboard.",
                                    503,
                                )
                            _panel(figure, item, specs[item.chart.chart_id])
                        put(
                            figure,
                            MARGIN,
                            PAGE_HEIGHT - 25,
                            f"Static {document_kind} export · PDF v1",
                            7,
                            "#627473",
                        )
                        put(
                            figure,
                            PAGE_WIDTH - 105,
                            PAGE_HEIGHT - 25,
                            f"Page {page + 1} of {page_count}",
                            7,
                        )
                        document.savefig(figure)
                    finally:
                        figure.clear()
            if monotonic() > deadline:
                raise ExportError("export_timeout", "PDF generation took too long.", 503)
            return buffer.getvalue()


def _panel(figure: Figure, item: Placement, spec: StaticSpec) -> None:
    half = item.width < CONTENT_WIDTH - 1
    title = lines(plain(item.title or item.chart.title), 38 if half else 84)
    notes = lines(caption(item.chart, spec), 52 if half else 110)
    title_height = len(title) * 11 + 18
    notes_height = len(notes) * 8.5 + 14
    rectangle = FancyBboxPatch(
        (item.x / PAGE_WIDTH, 1 - (item.top + item.height) / PAGE_HEIGHT),
        item.width / PAGE_WIDTH,
        item.height / PAGE_HEIGHT,
        boxstyle="round,pad=0.004",
        transform=figure.transFigure,
        facecolor=item.background_color or "white",
        edgecolor=item.border_color or "none",
        linewidth=0.7,
        zorder=-1,
    )
    figure.add_artist(rectangle)
    for index, line in enumerate(title):
        put(figure, item.x + 10, item.top + 10 + index * 11, line, 9, weight="bold")
    left = 180 if wide(spec) else 47
    bottom = item.top + item.height - notes_height - 47
    plot_height = item.height - title_height - notes_height - 64
    draw_chart(
        figure,
        spec,
        item.chart.chart_type,
        (
            (item.x + left) / PAGE_WIDTH,
            1 - bottom / PAGE_HEIGHT,
            (item.width - left - 18) / PAGE_WIDTH,
            plot_height / PAGE_HEIGHT,
        ),
        colors=item.colors,
        background=item.background_color,
    )
    for index, line in enumerate(notes):
        put(
            figure,
            item.x + 10,
            item.top + item.height - notes_height + 4 + index * 8.5,
            line,
            6.8,
            "#627473",
        )
