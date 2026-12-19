"""Pure profile/report orchestration; no DataFrame, storage, or executor access."""

from backend.app.decision.models import CleaningPlan, Decision, item_order
from backend.app.decision.rules import evaluate_rules
from backend.app.profiling.errors import ProfileInputError
from backend.app.profiling.models import DatasetProfile
from backend.app.quality.models import DatasetQualityReport


class CleaningDecisionEngine:
    def evaluate(self, profile: DatasetProfile, quality: DatasetQualityReport) -> CleaningPlan:
        if (
            profile.dataset_id != quality.dataset_id
            or profile.rule_version != quality.profile_rule_version
        ):
            raise ProfileInputError(
                "Decision inputs must describe the same dataset and profile version."
            )
        if profile.column_count != len(profile.columns) or len(
            {c.column_name for c in profile.columns}
        ) != len(profile.columns):
            raise ProfileInputError("Decision input has inconsistent column metadata.")
        for column in profile.columns:
            if (
                column.row_count != profile.row_count
                or column.missing_count + column.non_null_count != profile.row_count
            ):
                raise ProfileInputError("Decision input has inconsistent row metadata.")
        duplicates = [issue for issue in quality.issues if issue.id == "duplicate_rows:dataset"]
        if (
            profile.row_count
            and profile.column_count
            and (
                len(duplicates) != int(profile.duplicate_row_count > 0)
                or any(
                    issue.value != profile.duplicate_row_percentage
                    or issue.affected_rows != profile.duplicate_row_count
                    for issue in duplicates
                )
            )
        ):
            raise ProfileInputError("Decision inputs disagree about duplicate measurements.")
        found = sorted(evaluate_rules(profile, quality), key=item_order)
        actions = tuple(item for item in found if item.decision == Decision.APPLY)
        reviews = tuple(item for item in found if item.decision == Decision.REVIEW)
        abstentions = tuple(item for item in found if item.decision == Decision.ABSTAIN)
        return CleaningPlan(
            dataset_id=profile.dataset_id,
            profile_rule_version=profile.rule_version,
            quality_rule_version=quality.rule_version,
            actions=actions,
            review_items=reviews,
            abstentions=abstentions,
            summary=(
                f"{len(actions)} actions eligible for explicit execution, "
                f"{len(reviews)} items require review, and {len(abstentions)} abstentions. "
                "Identifiers are protected. No transformations were executed."
                + (
                    " Dataset has no rows or columns."
                    if not profile.row_count or not profile.column_count
                    else ""
                )
            ),
        )
