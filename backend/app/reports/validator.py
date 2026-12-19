"""Cross-artifact validation without changing or recalculating analytical evidence."""

import json
from collections import Counter

from backend.app.analysis.models import DataSource
from backend.app.profiling.models import ProfileOptions
from backend.app.quality.models import Dimension
from backend.app.reports.errors import ReportError
from backend.app.reports.models import SECTION_ORDER, Report
from backend.app.reports.sections import LIMITATIONS, availability, summary, warnings
from backend.app.reports.serializer import content_id, safe_dump


def validate_report(report: Report, *, verify_identity: bool = True) -> None:
    try:
        Report.model_validate_json(safe_dump(report))
        _validate(report, verify_identity)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ReportError() from exc


def _validate(report: Report, verify_identity: bool) -> None:
    def require(condition: bool) -> None:
        if not condition:
            raise ReportError()

    overview = report.dataset
    shape = (overview.row_count, overview.column_count)
    require(report.dataset_id == overview.dataset_id)
    require(report.generated_at.tzinfo is not None)
    require(report.metadata.section_order == SECTION_ORDER)
    columns = report.schema_profile.columns
    require(len({c.column_name for c in columns}) == len(columns))
    require(len(columns) + report.schema_profile.omitted_column_count == overview.column_count)
    require(len(columns) <= report.metadata.report_options.max_schema_columns)
    require(overview.columns_with_missingness <= overview.column_count)
    require(overview.duplicate_row_count <= overview.row_count)
    require(
        all(
            c.missing_count <= overview.row_count and c.unique_count <= overview.row_count
            for c in columns
        )
    )
    for artifact in (
        report.quality,
        report.cleaning.proposed_plan,
        report.cleaning.execution_result,
        report.eda,
        report.visualizations,
        report.insights,
    ):
        if artifact is not None:
            require(artifact.dataset_id == report.dataset_id)
    for analytical in (report.eda, report.visualizations, report.insights):
        if analytical:
            require((analytical.row_count, analytical.column_count) == shape)
            require(analytical.source == overview.source)
    if report.quality:
        quality = report.quality
        require(quality.profile_rule_version == report.schema_profile.profile_rule_version)
        require(quality.total_issues == len(quality.issues))
        require(len(quality.dimensions) == len(Dimension))
        require({d.dimension for d in quality.dimensions} == set(Dimension))
        require(len({i.id for i in quality.issues}) == len(quality.issues))
        require(
            quality.assessed_dimension_count == sum(d.score is not None for d in quality.dimensions)
        )
        for label, count in (
            ("critical", quality.critical_issue_count),
            ("warning", quality.warning_issue_count),
            ("info", quality.info_issue_count),
        ):
            require(count == sum(i.severity.value == label for i in quality.issues))
    cleaning = report.cleaning
    plan = cleaning.proposed_plan
    require(cleaning.proposed_action_count == (len(plan.actions) if plan else 0))
    require((cleaning.proposed_plan_source is None) == (plan is None))
    if plan:
        require(plan.profile_rule_version == report.schema_profile.profile_rule_version)
        if report.quality:
            require(plan.quality_rule_version == report.quality.rule_version)
    execution = cleaning.execution_result
    if execution:
        require(cleaning.execution_status == "executed" and cleaning.execution_reason is None)
        require(
            cleaning.executed_action_count
            == execution.operations_applied
            == len(execution.audit_log)
        )
        relevant = (
            (execution.cleaned_row_count, execution.cleaned_column_count)
            if (overview.source == DataSource.CLEANED)
            else (execution.original_row_count, execution.original_column_count)
        )
        require(relevant == shape)
        previous = (execution.original_row_count, execution.original_column_count)
        ids = set()
        for audit in execution.audit_log:
            require(audit.operation_id not in ids)
            ids.add(audit.operation_id)
            require((audit.rows_before, audit.columns_before) == previous)
            previous = (audit.rows_after, audit.columns_after)
        require(previous == (execution.cleaned_row_count, execution.cleaned_column_count))
    else:
        require(cleaning.execution_status == "not_available")
        require(cleaning.execution_reason == "execution_artifact_not_supplied")
        require(cleaning.executed_action_count == 0)
    known_columns: set[str] | None = None
    if report.eda:
        eda = report.eda
        all_columns = [name for names in eda.feature_types.values() for name in names]
        known_columns = set(all_columns)
        require(len(known_columns) == len(all_columns) == overview.column_count)
        require({c.column_name for c in columns}.issubset(known_columns))
        require(eda.duplicate_row_count == overview.duplicate_row_count)
        require(eda.missing_cell_count == overview.missing_cell_count)
        require(len(eda.missingness) == overview.column_count)
        missing = {m.column_name: m for m in eda.missingness}
        require(set(missing) == known_columns)
        require(sum(m.missing_count for m in eda.missingness) == overview.missing_cell_count)
        require(
            sum(m.missing_count > 0 for m in eda.missingness) == overview.columns_with_missingness
        )
        require(
            all(
                c.missing_count == missing[c.column_name].missing_count
                and c.missing_percentage == missing[c.column_name].missing_percentage
                for c in columns
            )
        )
    charts = report.visualizations
    chart_ids = {c.chart_id for c in charts.charts} if charts else set()
    if charts:
        require(len(chart_ids) == charts.generated_chart_count == len(charts.charts))
        require(len(charts.charts) <= charts.configuration.max_total_charts)
        require(
            charts.omitted_chart_count
            == len(charts.omitted_charts) + charts.omitted_details_truncated
        )
        require(len(charts.omitted_charts) <= charts.configuration.max_omitted_charts)
        if known_columns is not None:
            require(all(set(c.data_columns).issubset(known_columns) for c in charts.charts))
    insights = report.insights
    if insights:
        require(len({i.insight_id for i in insights.insights}) == len(insights.insights))
        require(insights.generated_insight_count == len(insights.insights))
        require(len(insights.insights) <= insights.configuration.max_total)
        for kind, count in Counter(i.insight_type for i in insights.insights).items():
            field = "max_" + ("quality" if kind.value == "data_quality" else kind.value)
            require(count <= getattr(insights.configuration, field))
        require(insights.omitted_insight_count == sum(insights.omitted_by_type.values()))
        require(
            insights.generation_metadata.llm_overlay_count
            == sum(i.llm_generated for i in insights.insights)
        )
        for insight in insights.insights:
            require(set(insight.visualization_ids).issubset(chart_ids))
            if known_columns is not None:
                require(set(insight.columns).issubset(known_columns))
    expected_warnings = warnings(report)
    limit = report.metadata.report_options.max_warnings
    require(report.warnings == expected_warnings[:limit])
    require(report.metadata.omitted_warning_count == max(0, len(expected_warnings) - limit))
    require(report.limitations == LIMITATIONS)
    require(report.metadata.availability == availability(report))
    require(
        report.metadata.generated_from
        == tuple(s.section for s in availability(report) if s.status != "not_available")
    )
    require(report.summary == summary(report))
    configuration = report.metadata.configuration
    require(
        set(configuration)
        == {"profile"}
        | {
            key
            for key, artifact in (
                ("eda", report.eda),
                ("visualizations", charts),
                ("insights", insights),
            )
            if artifact is not None
        }
    )
    ProfileOptions.model_validate(configuration["profile"])
    for key, options in (
        ("eda", report.eda.options if report.eda else None),
        ("visualizations", charts.configuration if charts else None),
        ("insights", insights.configuration if insights else None),
    ):
        if options is not None:
            require(configuration[key] == json.loads(safe_dump(options)))
    versions = {"profile": report.schema_profile.profile_rule_version}
    for key, version in (
        ("quality", report.quality.rule_version if report.quality else None),
        ("cleaning_plan", plan.plan_version if plan else None),
        ("cleaning_execution", execution.engine_version if execution else None),
        ("eda", report.eda.analysis_version if report.eda else None),
        ("visualizations", charts.visualization_version if charts else None),
        ("insights", insights.generation_metadata.version if insights else None),
    ):
        if version is not None:
            versions[key] = version
    require(report.metadata.engine_versions == versions)
    if verify_identity:
        require(report.report_id == content_id(report))
