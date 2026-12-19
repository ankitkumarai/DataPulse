"""Safe dashboard errors without unrelated dataset information."""


class DashboardError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def not_found() -> DashboardError:
    return DashboardError("dashboard_not_found", "Dashboard not found in this dataset.", 404)
