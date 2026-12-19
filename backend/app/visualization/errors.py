"""Safe typed boundary errors; raw library messages never reach HTTP clients."""


class VisualizationError(Exception):
    code = "visualization_error"
    message = "Visualization input is incompatible with its EDA report."


class VisualizationSerializationError(VisualizationError):
    code = "visualization_serialization_error"
    message = "A chart could not be represented as safe Plotly JSON."


class ChartUnavailable(VisualizationError):
    """A single supported chart lacks usable rendering data."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
