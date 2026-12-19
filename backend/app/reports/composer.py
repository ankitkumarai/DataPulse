"""Pure composition: no DataFrames, filesystem, analytical engines or provider calls."""

import json
from datetime import UTC, datetime

from pydantic import JsonValue

from backend.app.analysis.models import DataSource, EDAReport
from backend.app.cleaning.models import CleaningResult
from backend.app.decision.models import CleaningPlan
from backend.app.insights.models import InsightReport
from backend.app.profiling.models import DatasetProfile
from backend.app.quality.models import DatasetQualityReport
from backend.app.reports.errors import ReportError
from backend.app.reports.models import (
    CleaningSection,
    DatasetOverview,
    Report,
    ReportMetadata,
    ReportOptions,
    SchemaColumn,
    SchemaSection,
)
from backend.app.reports.sections import LIMITATIONS, availability, summary, warnings
from backend.app.reports.serializer import content_id, safe_dump
from backend.app.reports.validator import validate_report
from backend.app.visualization.models import VisualizationReport


class ReportComposer:
    def __init__(self, options: ReportOptions | None = None) -> None:
        self.options = options or ReportOptions()

    def compose(
        self,
        profile: DatasetProfile,
        *,
        source: DataSource,
        quality: DatasetQualityReport | None = None,
        plan: CleaningPlan | None = None,
        execution: CleaningResult | None = None,
        plan_source: DataSource | None = None,
        eda: EDAReport | None = None,
        visualizations: VisualizationReport | None = None,
        insights: InsightReport | None = None,
        generated_at: datetime | None = None,
    ) -> Report:
        try:
            # Revalidate unsafe model_copy inputs before using or projecting their fields.
            for artifact in (profile, quality, plan, execution, eda, visualizations, insights):
                if artifact is not None:
                    type(artifact).model_validate_json(safe_dump(artifact))
            if (
                profile.column_count != len(profile.columns)
                or len({c.column_name for c in profile.columns}) != profile.column_count
                or any(
                    c.row_count != profile.row_count
                    or c.missing_count + c.non_null_count != profile.row_count
                    for c in profile.columns
                )
            ):
                raise ReportError()
            configuration: dict[str, JsonValue] = {
                "profile": json.loads(safe_dump(profile.options))
            }
            versions = {"profile": profile.rule_version}
            for label, version, artifact in (
                ("quality", quality.rule_version if quality else "", quality),
                ("cleaning_plan", plan.plan_version if plan else "", plan),
                ("cleaning_execution", execution.engine_version if execution else "", execution),
                ("eda", eda.analysis_version if eda else "", eda),
                (
                    "visualizations",
                    visualizations.visualization_version if visualizations else "",
                    visualizations,
                ),
                ("insights", insights.generation_metadata.version if insights else "", insights),
            ):
                if artifact is not None:
                    versions[label] = version
            # Explicit domain-option allow-list; application settings are never accepted.
            if eda:
                configuration["eda"] = json.loads(safe_dump(eda.options))
            if visualizations:
                configuration["visualizations"] = json.loads(
                    safe_dump(visualizations.configuration)
                )
            if insights:
                configuration["insights"] = json.loads(safe_dump(insights.configuration))
            proposed = len(plan.actions) if plan else 0
            executed = execution.operations_applied if execution else 0
            report = Report(
                report_id="pending",
                dataset_id=profile.dataset_id,
                generated_at=generated_at or datetime.now(UTC),
                dataset=DatasetOverview(
                    dataset_id=profile.dataset_id,
                    source=source,
                    row_count=profile.row_count,
                    column_count=profile.column_count,
                    memory_usage_bytes=profile.memory_usage_bytes,
                    duplicate_row_count=profile.duplicate_row_count,
                    duplicate_row_percentage=profile.duplicate_row_percentage,
                    missing_cell_count=profile.missing_cell_count,
                    columns_with_missingness=sum(c.missing_count > 0 for c in profile.columns),
                ),
                schema_profile=SchemaSection(
                    columns=tuple(
                        SchemaColumn.model_validate(
                            c.model_dump(include=set(SchemaColumn.model_fields))
                        )
                        for c in profile.columns[: self.options.max_schema_columns]
                    ),
                    omitted_column_count=max(
                        0, profile.column_count - self.options.max_schema_columns
                    ),
                    profile_rule_version=profile.rule_version,
                ),
                quality=quality,
                cleaning=CleaningSection(
                    proposed_plan=plan,
                    proposed_plan_source=(plan_source or source) if plan else None,
                    execution_status="executed" if execution else "not_available",
                    execution_reason=None if execution else "execution_artifact_not_supplied",
                    execution_result=execution,
                    proposed_action_count=proposed,
                    executed_action_count=executed,
                    cleaning_summary=f"{proposed} proposed actions; "
                    f"{executed} recorded executions. "
                    + (
                        "Execution audit supplied; proposals are not inferred to be executed."
                        if execution
                        else "No execution artifact supplied; prior execution is unknown."
                    ),
                ),
                eda=eda,
                visualizations=visualizations,
                insights=insights,
                summary="",
                warnings=(),
                limitations=LIMITATIONS,
                metadata=ReportMetadata(
                    generated_from=(),
                    availability=(),
                    engine_versions=versions,
                    configuration=configuration,
                    omitted_warning_count=0,
                    report_options=self.options,
                ),
            ).model_copy(deep=True)
            all_warnings = warnings(report)
            available = availability(report)
            report = report.model_copy(
                update={
                    "warnings": all_warnings[: self.options.max_warnings],
                    "metadata": report.metadata.model_copy(
                        update={
                            "availability": available,
                            "generated_from": tuple(
                                s.section for s in available if s.status != "not_available"
                            ),
                            "omitted_warning_count": max(
                                0, len(all_warnings) - self.options.max_warnings
                            ),
                        }
                    ),
                }
            )
            report = report.model_copy(update={"summary": summary(report)})
            validate_report(report, verify_identity=False)
            report = report.model_copy(update={"report_id": content_id(report)})
            validate_report(report)
            return report
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ReportError() from exc
