"""Safe cleaning failures with the validated audit prefix retained for review."""

from backend.app.cleaning.models import AuditRecord


class CleaningError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.operation_id: str | None = None
        self.audit_log: tuple[AuditRecord, ...] = ()


class InvalidCleaningOperation(CleaningError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_cleaning_operation", message)


class InvalidColumn(CleaningError):
    def __init__(self) -> None:
        super().__init__(
            "invalid_column", "A requested column does not exist at this pipeline step."
        )


class CleaningValidationError(CleaningError):
    def __init__(self, message: str) -> None:
        super().__init__("cleaning_validation_failed", message)
