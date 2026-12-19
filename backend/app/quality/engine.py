"""Deterministic orchestration from DatasetProfile to DatasetQualityReport."""

from backend.app.profiling.models import DatasetProfile
from backend.app.quality.models import DatasetQualityReport, Recommendation, Severity
from backend.app.quality.rules import evaluate_rules
from backend.app.quality.scoring import (
    OVERALL_FORMULA,
    overall_score,
    score_dimensions,
    score_status,
)

SEVERITY_ORDER = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}


class QualityEngine:
    def evaluate(self, profile: DatasetProfile) -> DatasetQualityReport:
        evidence, found = evaluate_rules(profile)
        issues = tuple(
            sorted(
                found,
                key=lambda issue: (
                    SEVERITY_ORDER[issue.severity],
                    issue.category.value,
                    issue.column_name or "",
                    issue.id,
                ),
            )
        )
        dimensions = score_dimensions(evidence, issues)
        score = overall_score(dimensions)
        status = score_status(score)
        counts = {
            severity: sum(issue.severity == severity for issue in issues) for severity in Severity
        }
        assessed = sum(item.score is not None for item in dimensions)
        score_text = "not assessed" if score is None else f"{score:.2f} ({status.value})"
        summary = (
            f"Dataset contains {profile.row_count} rows and {profile.column_count} columns. "
            f"Heuristic quality score: {score_text}; {assessed}/5 dimensions assessed. "
            f"{profile.missing_cell_count} missing cells "
            f"and {profile.duplicate_row_count} duplicate rows. "
            f"Issues: {counts[Severity.CRITICAL]} critical, {counts[Severity.WARNING]} warning, "
            f"{counts[Severity.INFO]} informational. Unassessed dimensions are excluded "
            "and weights are renormalized; a high score does not validate unassessed properties. "
            "No cleaning was performed."
        )
        return DatasetQualityReport(
            dataset_id=profile.dataset_id,
            profile_rule_version=profile.rule_version,
            overall_score=score,
            overall_status=status,
            overall_formula=OVERALL_FORMULA,
            assessed_dimension_count=assessed,
            dimensions=dimensions,
            issues=issues,
            recommendations=tuple(
                Recommendation(
                    issue_id=issue.id, severity=issue.severity, message=issue.recommendation
                )
                for issue in issues
            ),
            total_issues=len(issues),
            critical_issue_count=counts[Severity.CRITICAL],
            warning_issue_count=counts[Severity.WARNING],
            info_issue_count=counts[Severity.INFO],
            summary=summary,
        )
