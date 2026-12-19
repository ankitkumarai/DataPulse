"""Safe public report errors; never include underlying exception text."""


class ReportError(Exception):
    code = "report_validation_error"
    message = "Analytical artifacts could not be composed into a consistent report."


class ReportSerializationError(ReportError):
    code = "report_serialization_error"
    message = "The analytical report could not be serialized safely."
