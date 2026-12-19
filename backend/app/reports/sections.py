"""Deterministic warning, availability and limitation projections; no analysis."""

from backend.app.reports.models import Limitation, Report, ReportWarning, SectionAvailability

LIMITATIONS = tuple(
    Limitation(code=code, description=description)
    for code, description in (
        ("causal_inference_not_performed", "Associations do not establish causation."),
        ("forecasting_not_performed", "No future behavior was predicted."),
        (
            "statistical_significance_not_performed",
            "No significance or normality tests were performed.",
        ),
        ("seasonality_analysis_not_performed", "Datetime coverage does not establish seasonality."),
        (
            "grouped_relationship_analysis_not_performed",
            "Grouped numeric comparisons remain deferred.",
        ),
        ("raw_text_nlp_not_performed", "Text summaries describe lengths, not text meaning."),
    )
)


def summary(report: Report) -> str:
    dataset = report.dataset
    status = report.quality.overall_status.value if report.quality else "not available"
    return (
        f"The {dataset.source.value} dataset contains {dataset.row_count} rows and "
        f"{dataset.column_count} columns. Quality status: {status}. "
        f"{dataset.columns_with_missingness} columns contain missing values. "
        f"{report.cleaning.proposed_action_count} cleaning actions proposed; "
        f"{report.cleaning.executed_action_count} actions recorded as executed. "
        f"{len(report.visualizations.charts) if report.visualizations else 0} charts and "
        f"{len(report.insights.insights) if report.insights else 0} insights included. "
        f"{len(report.warnings)} warnings listed; "
        f"{report.metadata.omitted_warning_count} additional warnings omitted."
    )


def availability(report: Report) -> tuple[SectionAvailability, ...]:
    result = []
    for section, artifact, count in (
        ("profile", report.schema_profile, report.dataset.column_count),
        (
            "quality",
            report.quality,
            report.quality.assessed_dimension_count if report.quality else 0,
        ),
        (
            "cleaning_plan",
            report.cleaning.proposed_plan,
            sum(
                len(items)
                for items in (
                    report.cleaning.proposed_plan.actions,
                    report.cleaning.proposed_plan.review_items,
                    report.cleaning.proposed_plan.abstentions,
                )
            )
            if report.cleaning.proposed_plan
            else 0,
        ),
        (
            "cleaning_execution",
            report.cleaning.execution_result,
            report.cleaning.executed_action_count,
        ),
        ("eda", report.eda, report.eda.row_count if report.eda else 0),
        (
            "visualizations",
            report.visualizations,
            len(report.visualizations.charts) if report.visualizations else 0,
        ),
        ("insights", report.insights, len(report.insights.insights) if report.insights else 0),
    ):
        result.append(
            SectionAvailability(
                section=section,
                status="not_available" if artifact is None else "available" if count else "empty",
                reason="artifact_not_supplied"
                if artifact is None
                else "no_results"
                if not count
                else None,
            )
        )
    return tuple(result)


def warnings(report: Report) -> tuple[ReportWarning, ...]:
    found: set[tuple[str, str, str, str]] = set()
    result: list[ReportWarning] = []

    def add(item: ReportWarning) -> None:
        key = (item.category, item.source, item.code, item.message)
        if key not in found:
            found.add(key)
            result.append(item)

    def emit(category: str, source: str, code: str, message: str) -> None:
        add(
            ReportWarning.model_validate(
                {"category": category, "source": source, "code": code, "message": message[:500]}
            )
        )

    for section in availability(report):
        if section.status != "available":
            emit(
                "insufficient_data",
                section.section,
                section.reason or "unavailable",
                f"{section.section}: {section.reason}.",
            )
    if report.schema_profile.omitted_column_count:
        emit("analysis_omitted", "profile", "schema_limit", "Schema display limit reached.")
    if report.quality:
        for issue in report.quality.issues:
            if issue.severity.value != "info":
                emit("data_quality", "quality", issue.id, issue.message)
    if report.cleaning.execution_result:
        execution = report.cleaning.execution_result
        for message in (*execution.validation_result.errors, *execution.validation_result.warnings):
            emit("cleaning", "cleaning", "validation", message)
        for audit in execution.audit_log:
            for message in (*audit.validation.errors, *audit.validation.warnings):
                emit("cleaning", "cleaning", "validation", message)
    if report.eda:
        for column in report.eda.numeric_analysis:
            if column.unavailable_reason:
                emit("analysis_omitted", "eda", "numeric_unavailable", column.unavailable_reason)
        for date in report.eda.datetime_analysis:
            if date.statistics.warning:
                emit("analysis_omitted", "eda", "datetime_uncertainty", date.statistics.warning)
        for exclusion in report.eda.correlations.excluded_columns:
            emit(
                "analysis_omitted",
                "eda",
                exclusion.reason,
                "A correlation column was excluded: " + exclusion.reason,
            )
    if report.visualizations:
        if report.visualizations.omitted_chart_count:
            emit(
                "visualization_omitted",
                "visualizations",
                "charts_omitted",
                f"{report.visualizations.omitted_chart_count} chart candidates were omitted.",
            )
        for chart in report.visualizations.charts:
            for message in chart.warnings:
                emit("visualization_omitted", "visualizations", "chart_warning", message)
    if report.insights:
        for message in report.insights.warnings:
            emit(
                "llm_unavailable" if message.startswith("llm_") else "analysis_omitted",
                "insights",
                message,
                message,
            )
        for insight in report.insights.insights:
            for message in insight.warnings:
                emit("analysis_omitted", "insights", "interpretation_caveat", message)
        if report.insights.omitted_insight_count:
            emit(
                "analysis_omitted",
                "insights",
                "insights_omitted",
                f"{report.insights.omitted_insight_count} insight candidates were omitted.",
            )
    return tuple(sorted(result, key=lambda w: (w.category, w.source, w.code, w.message)))
