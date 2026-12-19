"""Readable, bounded PDF composition for the complete analytical report."""

import json
from datetime import datetime
from time import monotonic

import matplotlib as mpl
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Ellipse, FancyBboxPatch, Rectangle

from backend.app.export.errors import ExportError
from backend.app.export.models import ExportOptions, Placement
from backend.app.export.pdf import (
    CONTENT_WIDTH,
    FOOTER,
    MARGIN,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    LimitedBuffer,
    _panel,
    put,
)
from backend.app.export.renderer import lines
from backend.app.export.validators import plain, static_spec
from backend.app.reports.models import Report


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def _before_visualizations(report: Report) -> list[tuple[str, list[str]]]:
    dataset = report.dataset
    overview = [
        report.summary,
        f"Dataset ID: {report.dataset_id}",
        f"Source: {dataset.source.value}",
        f"Rows: {dataset.row_count:,}",
        f"Columns: {dataset.column_count:,}",
        f"Memory: {dataset.memory_usage_bytes:,} bytes",
        f"Duplicate rows: {dataset.duplicate_row_count:,} ({dataset.duplicate_row_percentage:g}%)",
        f"Missing cells: {dataset.missing_cell_count:,} across "
        f"{dataset.columns_with_missingness:,} columns",
    ]
    schema = [
        (
            f"{column.column_name} — {column.semantic_type}; "
            f"stored as {column.pandas_dtype}; missing {column.missing_count:,} "
            f"({column.missing_percentage:g}%); unique {column.unique_count:,} "
            f"({column.unique_percentage:g}%)"
            + ("; constant" if column.is_constant else "")
            + ("; possible identifier" if column.is_potential_identifier else "")
            + ("; high cardinality" if column.is_high_cardinality else "")
        )
        for column in report.schema_profile.columns
    ]
    if report.schema_profile.omitted_column_count:
        schema.append(
            f"{report.schema_profile.omitted_column_count:,} additional columns were omitted "
            "by the configured report limit."
        )

    quality: list[str]
    if report.quality is None:
        quality = ["Quality assessment was not available."]
    else:
        overall_score = (
            report.quality.overall_score
            if report.quality.overall_score is not None
            else "Not assessed"
        )
        quality = [
            report.quality.summary,
            f"Overall score: {overall_score}; status: {report.quality.overall_status.value}",
            f"Issues: {report.quality.total_issues:,} total; "
            f"{report.quality.critical_issue_count:,} critical; "
            f"{report.quality.warning_issue_count:,} warnings; "
            f"{report.quality.info_issue_count:,} informational",
        ]
        quality.extend(
            f"{dimension.dimension.value}: "
            f"{dimension.score if dimension.score is not None else 'Not assessed'}; "
            f"{dimension.status.value}. {dimension.explanation}"
            for dimension in report.quality.dimensions
        )
        quality.extend(
            f"{issue.severity.value.upper()} — {issue.title}: {issue.message} "
            f"Recommendation: {issue.recommendation}"
            for issue in report.quality.issues
        )

    cleaning = [
        report.cleaning.cleaning_summary,
        f"Suggested safe changes: {report.cleaning.proposed_action_count:,}",
        f"Applied changes: {report.cleaning.executed_action_count:,}",
        f"Execution status: {report.cleaning.execution_status.replace('_', ' ')}",
    ]
    plan = report.cleaning.proposed_plan
    if plan is not None:
        for name, items in (
            ("Apply", plan.actions),
            ("Review", plan.review_items),
            ("Skipped", plan.abstentions),
        ):
            cleaning.extend(
                f"{name}: {(item.operation_type.value if item.operation_type else 'information')}"
                f"{f' on {item.column_name}' if item.column_name else ''}. {item.reason}"
                for item in items
            )

    eda: list[str]
    if report.eda is None:
        eda = ["Exploratory analysis was not available."]
    else:
        eda = [
            report.eda.summary,
            f"Missing cells: {report.eda.missing_cell_count:,}; duplicate rows: "
            f"{report.eda.duplicate_row_count:,}",
        ]
        for item in report.eda.numeric_analysis:
            statistics = _json(item.statistics.model_dump(mode="json", exclude_none=True))
            eda.append(
                f"{item.column_name}: {item.distribution_shape.value}; missing "
                f"{item.missing_count:,}; statistics {statistics}"
            )
        eda.extend(
            f"{item.column_name}: {item.unique_count:,} categories; missing "
            f"{item.missing_count:,}; top values "
            f"{_json([value.model_dump(mode='json') for value in item.top_values])}"
            for item in report.eda.categorical_analysis
        )
        eda.extend(
            f"{item.column_name}: datetime statistics "
            f"{_json(item.statistics.model_dump(mode='json', exclude_none=True))}"
            for item in report.eda.datetime_analysis
        )
        eda.extend(
            f"{item.column_name}: text values {item.non_null_count:,}; unique "
            f"{item.unique_count:,}; length {item.min_length} to {item.max_length}"
            for item in report.eda.text_analysis
        )
        eda.extend(
            f"Relationship: {item.column_a} and {item.column_b}; correlation "
            f"{item.correlation:g} from {item.pair_count:,} pairs"
            for item in report.eda.relationships
        )
        eda.extend(f"Finding: {item.message}" for item in report.eda.findings)
        eda.extend(f"Limitation: {item}" for item in report.eda.limitations)

    return [
        ("Dataset overview", overview),
        ("Schema / Profile", schema or ["No schema columns were included."]),
        ("Data quality", quality),
        ("Cleaning", cleaning),
        ("Exploratory analysis", eda),
    ]


def _after_visualizations(report: Report) -> list[tuple[str, list[str]]]:
    insights: list[str]
    if report.insights is None:
        insights = ["Insights were not available."]
    else:
        insights = [report.insights.summary]
        insights.extend(
            f"{item.severity.value.upper()} — {item.title}: {item.summary} "
            f"{item.detailed_explanation} Evidence: {_json(item.evidence)}"
            for item in report.insights.insights
        )
        insights.extend(f"Warning: {warning}" for warning in report.insights.warnings)

    warnings = [
        f"{item.category.replace('_', ' ')} — {item.message} "
        f"(source: {item.source}; code: {item.code})"
        for item in report.warnings
    ] or ["No warnings were listed."]
    if report.metadata.omitted_warning_count:
        warnings.append(
            f"{report.metadata.omitted_warning_count:,} additional warnings were omitted "
            "by the configured report limit."
        )
    limitations = [
        f"{item.code.replace('_', ' ')}: {item.description}" for item in report.limitations
    ] or ["No limitations were listed."]
    metadata = [
        f"Report ID: {report.report_id}",
        f"Report version: {report.report_version}",
        f"Generated from: {', '.join(report.metadata.generated_from)}",
        "Section availability: "
        + "; ".join(
            f"{item.section}={item.status}" + (f" ({item.reason})" if item.reason else "")
            for item in report.metadata.availability
        ),
        f"Engine versions: {_json(report.metadata.engine_versions)}",
        f"Configuration: {_json(report.metadata.configuration)}",
    ]
    return [
        ("Insights", insights),
        ("Summary", [report.summary]),
        ("Warnings", warnings),
        ("Limitations", limitations),
        ("Report details", metadata),
    ]


PRIMARY = "#0f766e"
PRIMARY_DARK = "#123b36"
MINT = "#e8f5ef"
PALE = "#f5f9f7"
BORDER = "#d7e5df"
MUTED = "#60736f"
PAGE_TOP = 48.0
PAGE_BOTTOM = PAGE_HEIGHT - FOOTER - 8
SECTION_ICONS = {
    "Dataset overview": "▦",
    "Schema / Profile": "▦",
    "Data quality": "✓",
    "Cleaning": "✦",
    "Exploratory analysis": "↗",
    "Visualizations": "▥",
    "Insights": "◆",
    "Summary": "≡",
    "Warnings": "!",
    "Limitations": "i",
    "Report details": "●",
}


def _box(
    figure: Figure,
    x: float,
    top: float,
    width: float,
    height: float,
    facecolor: str,
    edgecolor: str = "none",
    radius: float = 0.012,
    linewidth: float = 0.7,
) -> None:
    figure.add_artist(
        FancyBboxPatch(
            (x / PAGE_WIDTH, 1 - (top + height) / PAGE_HEIGHT),
            width / PAGE_WIDTH,
            height / PAGE_HEIGHT,
            boxstyle=f"round,pad=0.004,rounding_size={radius}",
            transform=figure.transFigure,
            facecolor=facecolor,
            edgecolor=edgecolor,
            linewidth=linewidth,
            zorder=-2,
        )
    )


def _icon(figure: Figure, x: float, top: float, symbol: str, size: float = 23) -> None:
    figure.add_artist(
        Ellipse(
            ((x + size / 2) / PAGE_WIDTH, 1 - (top + size / 2) / PAGE_HEIGHT),
            size / PAGE_WIDTH,
            size / PAGE_HEIGHT,
            transform=figure.transFigure,
            facecolor=MINT,
            edgecolor="#b9d9ce",
            linewidth=0.7,
            zorder=-1,
        )
    )
    put(figure, x + size * 0.31, top + size * 0.22, symbol, 9, PRIMARY, "bold")


def _section_heading(figure: Figure, top: float, title: str, continued: bool = False) -> float:
    _icon(figure, MARGIN, top, SECTION_ICONS.get(title, "•"))
    label = f"{title} · continued" if continued else title
    put(figure, MARGIN + 32, top + 1, label, 16, PRIMARY_DARK, "bold")
    put(
        figure,
        MARGIN + 32,
        top + 22,
        "Structured evidence from the analyzed dataset",
        7,
        MUTED,
    )
    return top + 42


def _table_header(figure: Figure, top: float) -> float:
    _box(figure, MARGIN, top, CONTENT_WIDTH, 23, PRIMARY)
    put(figure, MARGIN + 11, top + 6, "#", 7, "white", "bold")
    put(figure, MARGIN + 42, top + 6, "EVIDENCE AND INTERPRETATION", 7, "white", "bold")
    return top + 27


def _new_figure() -> Figure:
    figure = Figure(
        figsize=(PAGE_WIDTH / 72, PAGE_HEIGHT / 72),
        dpi=100,
        facecolor="white",
    )
    put(figure, MARGIN, 23, "DataForge-AI", 9, PRIMARY, "bold")
    put(figure, PAGE_WIDTH - 155, 23, "COMPLETE ANALYTICAL REPORT", 6.5, MUTED, "bold")
    figure.add_artist(
        Rectangle(
            (MARGIN / PAGE_WIDTH, 1 - 39 / PAGE_HEIGHT),
            CONTENT_WIDTH / PAGE_WIDTH,
            0.8 / PAGE_HEIGHT,
            transform=figure.transFigure,
            facecolor=BORDER,
            edgecolor="none",
        )
    )
    return figure


def _cover(figure: Figure, report: Report, dataset_name: str, generated_at: datetime) -> None:
    hero_top, hero_height = 49.0, 305.0
    _box(figure, MARGIN, hero_top, CONTENT_WIDTH, hero_height, PRIMARY_DARK, PRIMARY_DARK)
    put(figure, MARGIN + 25, hero_top + 28, "DATAFORGE-AI", 8, "#a9ded0", "bold")
    put(figure, MARGIN + 25, hero_top + 66, "Complete analytical", 25, "white", "bold")
    put(figure, MARGIN + 25, hero_top + 99, "report", 25, "white", "bold")
    for index, line in enumerate(lines(dataset_name, 44)[:2]):
        put(figure, MARGIN + 25, hero_top + 151 + index * 19, line, 13, "#d8eee7", "bold")
    put(
        figure,
        MARGIN + 25,
        hero_top + 202,
        f"Generated {generated_at:%d %b %Y · %H:%M UTC}",
        8,
        "#bcd8cf",
    )
    put(figure, MARGIN + 25, hero_top + 222, f"Dataset ID  {report.dataset_id}", 7, "#9fc8bc")

    # A compact vector analytics mark gives the cover a visual anchor without an image asset.
    mark_x, mark_top = PAGE_WIDTH - MARGIN - 142, hero_top + 55
    _box(figure, mark_x, mark_top, 112, 138, "#174a43", "#2f6960")
    for offset, height in enumerate((37, 64, 91, 54)):
        figure.add_artist(
            Rectangle(
                ((mark_x + 18 + offset * 20) / PAGE_WIDTH, 1 - (mark_top + 111) / PAGE_HEIGHT),
                10 / PAGE_WIDTH,
                height / PAGE_HEIGHT,
                transform=figure.transFigure,
                facecolor="#8fd4c1" if offset != 2 else "#d3ef94",
                edgecolor="none",
            )
        )
    put(figure, mark_x + 18, mark_top + 118, "ANALYSIS  •  EVIDENCE", 5.8, "#bcd8cf", "bold")

    overview_top = 374.0
    _icon(figure, MARGIN, overview_top, SECTION_ICONS["Dataset overview"])
    put(figure, MARGIN + 32, overview_top + 1, "Dataset overview", 16, PRIMARY_DARK, "bold")
    put(
        figure, MARGIN + 32, overview_top + 22, "A compact view of scale and completeness", 7, MUTED
    )

    dataset = report.dataset
    metrics = (
        ("ROWS", f"{dataset.row_count:,}"),
        ("COLUMNS", f"{dataset.column_count:,}"),
        ("MISSING CELLS", f"{dataset.missing_cell_count:,}"),
        ("DUPLICATES", f"{dataset.duplicate_row_count:,}"),
    )
    card_gap = 9.0
    card_width = (CONTENT_WIDTH - card_gap * 3) / 4
    cards_top = overview_top + 50
    for index, (label, value) in enumerate(metrics):
        x = MARGIN + index * (card_width + card_gap)
        _box(figure, x, cards_top, card_width, 67, PALE, BORDER)
        put(figure, x + 11, cards_top + 12, label, 6.3, MUTED, "bold")
        put(figure, x + 11, cards_top + 31, value, 17, PRIMARY_DARK, "bold")

    summary_top = cards_top + 83
    summary_lines = lines(plain(report.summary), 100)[:4]
    summary_height = max(58.0, 26 + len(summary_lines) * 10)
    _box(figure, MARGIN, summary_top, CONTENT_WIDTH, summary_height, MINT, "#c8e2d8")
    put(figure, MARGIN + 13, summary_top + 11, "EXECUTIVE SNAPSHOT", 6.5, PRIMARY, "bold")
    for index, line in enumerate(summary_lines):
        put(figure, MARGIN + 13, summary_top + 28 + index * 10, line, 8, PRIMARY_DARK)

    details_top = summary_top + summary_height + 14
    detail_width = (CONTENT_WIDTH - 9) / 2
    details = (
        ("SOURCE", dataset.source.value.replace("_", " ").title()),
        ("MEMORY", f"{dataset.memory_usage_bytes / 1024:.1f} KB"),
    )
    for index, (label, value) in enumerate(details):
        x = MARGIN + index * (detail_width + 9)
        _box(figure, x, details_top, detail_width, 48, "white", BORDER)
        put(figure, x + 12, details_top + 9, label, 6.2, MUTED, "bold")
        put(figure, x + 12, details_top + 24, value, 9, PRIMARY_DARK, "bold")


def compose_full_report(
    report: Report,
    dataset_name: str,
    generated_at: datetime,
    options: ExportOptions,
) -> tuple[bytes, int]:
    deadline = monotonic() + options.max_seconds
    page_count = 0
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
                    "Title": plain(f"DataForge-AI full report — {dataset_name}"),
                    "Author": "DataForge-AI",
                    "Creator": "DataForge-AI Full Report PDF Export",
                    "CreationDate": generated_at,
                    "ModDate": None,
                },
            ) as document:

                def save(figure: Figure) -> None:
                    nonlocal page_count
                    if monotonic() > deadline:
                        raise ExportError("export_timeout", "PDF generation took too long.", 503)
                    if page_count + 1 > options.max_pages:
                        raise ExportError(
                            "export_page_limit", "The complete report exceeds the PDF page limit."
                        )
                    figure.add_artist(
                        Rectangle(
                            (MARGIN / PAGE_WIDTH, 31 / PAGE_HEIGHT),
                            CONTENT_WIDTH / PAGE_WIDTH,
                            0.8 / PAGE_HEIGHT,
                            transform=figure.transFigure,
                            facecolor=BORDER,
                            edgecolor="none",
                        )
                    )
                    put(figure, MARGIN, PAGE_HEIGHT - 24, "DataForge-AI · Full report", 7, MUTED)
                    put(
                        figure,
                        PAGE_WIDTH - 80,
                        PAGE_HEIGHT - 25,
                        f"Page {page_count + 1}",
                        7,
                    )
                    document.savefig(figure)
                    figure.clear()
                    page_count += 1

                figure = _new_figure()
                _cover(figure, report, dataset_name, generated_at)
                save(figure)

                figure = _new_figure()
                top = PAGE_TOP

                def text_section(title: str, rows: list[str]) -> None:
                    nonlocal figure, top
                    if top + 82 > PAGE_BOTTOM:
                        save(figure)
                        figure = _new_figure()
                        top = PAGE_TOP
                    top = _section_heading(figure, top, title)
                    top = _table_header(figure, top)
                    for row_index, row in enumerate(rows, start=1):
                        wrapped = lines(plain(str(row)), 91) or [""]
                        row_height = max(31.0, len(wrapped) * 10 + 15)
                        if top + row_height > PAGE_BOTTOM:
                            save(figure)
                            figure = _new_figure()
                            top = _section_heading(figure, PAGE_TOP, title, continued=True)
                            top = _table_header(figure, top)
                        fill = PALE if row_index % 2 else "white"
                        _box(
                            figure, MARGIN, top, CONTENT_WIDTH, row_height, fill, BORDER, 0.006, 0.5
                        )
                        _box(figure, MARGIN, top, 4, row_height, PRIMARY, PRIMARY, 0.003, 0)
                        put(figure, MARGIN + 13, top + 10, f"{row_index:02d}", 6.5, PRIMARY, "bold")
                        for line_index, line in enumerate(wrapped):
                            put(
                                figure,
                                MARGIN + 43,
                                top + 9 + line_index * 10,
                                line,
                                7.7,
                                PRIMARY_DARK,
                            )
                        top += row_height + 5
                    top += 16

                # The overview is deliberately part of the cover page; later sections flow
                # continuously and use available space before a new page is created.
                for title, rows in _before_visualizations(report)[1:]:
                    text_section(title, rows)

                visualizations = report.visualizations
                if visualizations is None:
                    text_section("Visualizations", ["Visualizations were not available."])
                else:
                    text_section(
                        "Visualizations",
                        [visualizations.summary]
                        + [
                            f"{chart.title}: {chart.description} Reason: {chart.reason}"
                            for chart in visualizations.charts
                        ],
                    )
                    charts = list(visualizations.charts)
                    if charts:
                        save(figure)
                    for first in range(0, len(charts), 4):
                        page_charts = charts[first : first + 4]
                        figure = _new_figure()
                        top = _section_heading(figure, PAGE_TOP, "Visualizations")
                        panel_gap = 13.0
                        panel_width = (CONTENT_WIDTH - panel_gap) / 2
                        panel_height = (PAGE_BOTTOM - top - panel_gap) / 2
                        for offset, chart in enumerate(page_charts):
                            row, column = divmod(offset, 2)
                            _panel(
                                figure,
                                Placement(
                                    f"report-chart-{first + offset}",
                                    chart,
                                    page_count,
                                    MARGIN + column * (panel_width + panel_gap),
                                    top + row * (panel_height + panel_gap),
                                    panel_width,
                                    panel_height,
                                ),
                                static_spec(chart),
                            )
                        save(figure)
                    if charts:
                        figure = _new_figure()
                        top = PAGE_TOP

                for title, rows in _after_visualizations(report):
                    text_section(title, rows)
                save(figure)
        return buffer.getvalue(), page_count
