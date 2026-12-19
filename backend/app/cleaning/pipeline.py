"""Ordered, fail-safe execution; only a fully validated working result is returned."""

from uuid import UUID

import pandas as pd

from backend.app.cleaning.errors import CleaningError, CleaningValidationError
from backend.app.cleaning.models import (
    AuditRecord,
    CleaningOutput,
    CleaningPlan,
    CleaningResult,
    CleaningValidationResult,
    ValidationCheck,
)
from backend.app.cleaning.operations import apply_operation
from backend.app.cleaning.validators import validate_input


class CleaningPipeline:
    def run(
        self, dataframe: pd.DataFrame, plan: CleaningPlan, *, dataset_id: UUID | None = None
    ) -> CleaningOutput:
        validate_input(dataframe)
        working = dataframe.copy(deep=True)
        audit: list[AuditRecord] = []
        for spec in plan.operations:
            try:
                applied = apply_operation(working, spec)
                if not applied.audit.validation.passed or applied.dataframe.shape != (
                    applied.audit.rows_after,
                    applied.audit.columns_after,
                ):
                    raise CleaningValidationError(
                        "Operation output does not match its validated audit."
                    )
                working = applied.dataframe
                audit.append(applied.audit)
            except CleaningError as exc:
                exc.operation_id = spec.operation_id
                exc.audit_log = tuple(audit)
                raise
        removed = tuple(name for name in dataframe.columns if name not in working.columns)
        rows_removed = len(dataframe) - len(working)
        if rows_removed != sum(record.rows_removed for record in audit):
            raise CleaningValidationError("Pipeline row accounting does not balance.")
        if len(removed) != sum(len(record.columns_removed) for record in audit):
            raise CleaningValidationError("Pipeline column accounting does not balance.")
        validation = CleaningValidationResult(
            passed=True,
            checks=(
                ValidationCheck(name="all_operation_postconditions", passed=True),
                ValidationCheck(name="row_and_column_accounting", passed=True),
            ),
            warnings=("No columns remain after explicit column removal.",)
            if not len(working.columns)
            else (),
        )
        return CleaningOutput(
            metadata=CleaningResult(
                dataset_id=dataset_id,
                original_row_count=len(dataframe),
                cleaned_row_count=len(working),
                original_column_count=len(dataframe.columns),
                cleaned_column_count=len(working.columns),
                operations_applied=len(audit),
                rows_removed=rows_removed,
                columns_removed=removed,
                audit_log=tuple(audit),
                validation_result=validation,
            ),
            cleaned_dataframe=working,
        )
