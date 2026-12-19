"""Closed, bounded dashboard contracts; coordinates describe presentation only."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

GRID_COLUMNS = 12
MAX_ROWS = 120
MIN_WIDTH = 0.5
MAX_WIDTH = 12
MIN_HEIGHT = 0.5
MAX_HEIGHT = MAX_ROWS
MAX_WIDGETS = 30
MAX_DASHBOARDS = 100
MAX_BODY_BYTES = 64 * 1024


class DashboardModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        json_schema_serialization_defaults_required=True,
    )


class DashboardWidget(DashboardModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    widget_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    chart_id: str = Field(min_length=1, max_length=100)
    x: float = Field(ge=0, le=GRID_COLUMNS - MIN_WIDTH, strict=True)
    y: float = Field(ge=0, le=MAX_ROWS - MIN_HEIGHT, strict=True)
    width: float = Field(ge=MIN_WIDTH, le=MAX_WIDTH, strict=True)
    height: float = Field(ge=MIN_HEIGHT, le=MAX_HEIGHT, strict=True)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    border_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    background_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    colors: tuple[Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")], ...] | None = Field(
        default=None, max_length=12
    )

    @model_validator(mode="after")
    def within_grid(self) -> Self:
        if self.title is not None and not self.title.strip():
            raise ValueError("Chart title must contain text")
        if self.x + self.width > GRID_COLUMNS or self.y + self.height > MAX_ROWS:
            raise ValueError("Widget extends outside the dashboard grid")
        return self


def overlaps(a: DashboardWidget, b: DashboardWidget) -> bool:
    return (
        a.x < b.x + b.width
        and b.x < a.x + a.width
        and a.y < b.y + b.height
        and b.y < a.y + a.height
    )


class DashboardCreate(DashboardModel):
    name: str = Field(default="Untitled dashboard", min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    widgets: tuple[DashboardWidget, ...] = Field(default=(), max_length=MAX_WIDGETS)

    @model_validator(mode="after")
    def valid_configuration(self) -> Self:
        if not self.name.strip():
            raise ValueError("Dashboard name must contain text")
        if len({w.widget_id for w in self.widgets}) != len(self.widgets):
            raise ValueError("Widget IDs must be unique")
        if len({w.chart_id for w in self.widgets}) != len(self.widgets):
            raise ValueError("Chart references must be unique")
        for index, widget in enumerate(self.widgets):
            if any(overlaps(widget, other) for other in self.widgets[index + 1 :]):
                raise ValueError("Dashboard widgets must not overlap")
        return self

    def canonical(self) -> "DashboardCreate":
        return DashboardCreate(
            name=self.name.strip(),
            description=self.description.strip(),
            widgets=tuple(sorted(self.widgets, key=lambda w: (w.y, w.x, w.chart_id))),
        )


class DashboardUpdate(DashboardCreate):
    version: int = Field(ge=1, strict=True)


class Dashboard(DashboardCreate):
    dashboard_id: UUID
    dataset_id: UUID
    version: int = Field(ge=1, strict=True)
    created_at: datetime
    updated_at: datetime


class DashboardLimits(DashboardModel):
    grid_columns: int = GRID_COLUMNS
    max_rows: int = MAX_ROWS
    min_width: float = MIN_WIDTH
    max_width: int = MAX_WIDTH
    min_height: float = MIN_HEIGHT
    max_height: int = MAX_HEIGHT
    max_widgets: int = MAX_WIDGETS
    max_dashboards: int = MAX_DASHBOARDS
    default_width: int = 6
    default_height: int = 4


class DashboardCollection(DashboardModel):
    dataset_id: UUID
    dashboards: tuple[Dashboard, ...] = Field(max_length=MAX_DASHBOARDS)
    limits: DashboardLimits = Field(default_factory=DashboardLimits)
