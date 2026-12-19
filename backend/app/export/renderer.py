"""Draw supplied coordinates/summaries, never histogram or box statistics."""

import unicodedata
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from textwrap import fill, wrap

from matplotlib import get_data_path
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter, date2num
from matplotlib.figure import Figure
from matplotlib.ft2font import FT2Font
from matplotlib.ticker import MaxNLocator

from backend.app.export.errors import ExportError
from backend.app.export.validators import Bar, Box, Heatmap, Pie, Scatter, StaticSpec, plain
from backend.app.visualization.models import ChartType

COLOR = "#207eb1"


@lru_cache(maxsize=1)
def glyphs() -> frozenset[int]:
    font = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    return frozenset(FT2Font(str(font)).get_charmap())


def text(value: str) -> str:
    return "".join(
        " "
        if unicodedata.category(c).startswith("C")
        else c
        if ord(c) in glyphs()
        else f"[U+{ord(c):04X}]"
        for c in value
    )


def lines(value: str, width: int) -> list[str]:
    return wrap(
        text(value), width=max(8, width), break_long_words=True, break_on_hyphens=False
    ) or [""]


def categories(spec: StaticSpec) -> list[str]:
    return (
        [plain(value) for value in spec.layout.xaxis.ticktext]
        if isinstance(spec.data[0], Bar) and spec.data[0].width is None
        else []
    )


def wide(spec: StaticSpec) -> bool:
    labels = categories(spec)
    return len(labels) > 6 or any(len(text(label)) > 18 for label in labels)


def draw_chart(
    figure: Figure,
    spec: StaticSpec,
    kind: ChartType,
    rect: tuple[float, float, float, float],
    *,
    colors: tuple[str, ...] | None = None,
    background: str | None = None,
) -> Axes:
    axis = figure.add_axes(rect)
    axis.set_facecolor(background or "white")
    color = colors[0] if colors else COLOR
    trace = spec.data[0]
    xlabel, ylabel = (
        text(plain(spec.layout.xaxis.title.text)),
        text(plain(spec.layout.yaxis.title.text)),
    )
    if isinstance(trace, Pie):
        axis.pie(
            trace.values,
            labels=[fill(text(plain(v)), 18) for v in trace.labels],
            autopct="%1.1f%%",
            textprops={"fontsize": 7},
            wedgeprops={"width": 1 - trace.hole},
            colors=colors or None,
        )
        return axis
    if isinstance(trace, Heatmap):
        import numpy as np

        matrix = np.array([[float("nan") if v is None else v for v in row] for row in trace.z])
        cmap = (
            LinearSegmentedColormap.from_list(
                "dashboard", colors if len(colors) > 1 else ("#ffffff", colors[0])
            )
            if colors
            else "RdBu_r"
        )
        rendered = axis.imshow(matrix, vmin=-1, vmax=1, cmap=cmap, aspect="auto")
        axis.set_xticks(
            range(len(trace.x)),
            [text(plain(v)) for v in spec.layout.xaxis.ticktext],
            rotation=45,
            ha="right",
            fontsize=6,
        )
        axis.set_yticks(
            range(len(trace.y)), [text(plain(v)) for v in spec.layout.yaxis.ticktext], fontsize=6
        )
        figure.colorbar(rendered, ax=axis, fraction=0.035, pad=0.03)
        return axis
    if isinstance(trace, Box):
        # bxp consumes the Phase 7 five-number summary; boxplot() would recalculate it.
        axis.bxp(
            [
                {
                    "q1": trace.q1[0],
                    "med": trace.median[0],
                    "q3": trace.q3[0],
                    "whislo": trace.lowerfence[0],
                    "whishi": trace.upperfence[0],
                    "label": fill(text(plain(trace.name)), 32),
                    "fliers": [],
                }
            ],
            showfliers=False,
            patch_artist=True,
            boxprops={"facecolor": color if colors else "#d3e9f5", "edgecolor": color},
            medianprops={"color": color},
            whiskerprops={"color": color},
            capprops={"color": color},
        )
    elif isinstance(trace, Bar):
        if kind == ChartType.HISTOGRAM:
            assert trace.width is not None
            axis.bar(trace.x, trace.y, width=trace.width, color=color, linewidth=0)
        else:
            labels = [fill(text(label), 26) for label in categories(spec)]
            positions = list(range(len(labels)))
            if wide(spec):
                axis.barh(positions, trace.y, color=color, height=0.7)
                axis.set_yticks(positions, labels, fontsize=8)
                axis.invert_yaxis()
                xlabel, ylabel = ylabel, xlabel
            else:
                axis.bar(positions, trace.y, color=color, width=0.7)
                axis.set_xticks(positions, labels, fontsize=8)
    elif isinstance(trace, Scatter):
        if kind in {ChartType.LINE, ChartType.AREA}:
            try:
                dates = [datetime.fromisoformat(str(value)) for value in trace.x]
            except (ValueError, OverflowError) as exc:
                raise ExportError(
                    "export_invalid_chart", "A chart contains unsupported date coordinates."
                ) from exc
            # Matplotlib dates currently ships without annotations for these public functions.
            coordinates = date2num(dates)  # type: ignore[no-untyped-call]
            axis.plot(coordinates, trace.y, color=color, marker="o", markersize=2, linewidth=1)
            if kind == ChartType.AREA:
                axis.fill_between(coordinates, trace.y, color=color, alpha=0.25)
            locator = AutoDateLocator(minticks=3, maxticks=5)  # type: ignore[no-untyped-call]
            axis.xaxis.set_major_locator(locator)
            axis.xaxis.set_major_formatter(ConciseDateFormatter(locator))  # type: ignore[no-untyped-call]
            axis.tick_params(axis="x", labelrotation=25)
        else:
            axis.scatter(trace.x, trace.y, color=color, s=9, linewidths=0)
    axis.set_xlabel(fill(xlabel, 44), fontsize=8)
    axis.set_ylabel(fill(ylabel, 44), fontsize=8)
    axis.tick_params(labelsize=8)
    axis.set_axisbelow(True)
    axis.grid(axis="x" if wide(spec) else "y", color="#e3eae7", linewidth=0.5)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_color("#ccd8d2")
    if kind not in {
        ChartType.BAR,
        ChartType.MISSINGNESS,
        ChartType.BOX,
        ChartType.LINE,
        ChartType.AREA,
    }:
        axis.xaxis.set_major_locator(MaxNLocator(nbins=4))
    if not wide(spec):
        axis.yaxis.set_major_locator(MaxNLocator(nbins=5))
    if spec.layout.showlegend and trace.name:
        axis.legend([fill(text(plain(trace.name)), 26)], fontsize=7, loc="best")
    return axis
