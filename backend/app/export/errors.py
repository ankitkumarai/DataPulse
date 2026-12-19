"""Safe export failures; renderer exception text never reaches the client."""


class ExportError(Exception):
    def __init__(
        self,
        code: str = "export_render_failed",
        message: str = "Could not export this dashboard. Please retry.",
        status_code: int = 422,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
