"""Bounded export metadata and deterministic presentation plan."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.app.dashboard.models import MAX_WIDGETS
from backend.app.visualization.models import ChartSpec


class ExportOptions(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_pages: int = Field(default=32, ge=1, le=32)
    max_file_size_mb: int = Field(default=20, ge=1, le=20)
    max_seconds: int = Field(default=60, ge=1, le=120)


class DashboardExport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dashboard_id: UUID
    dataset_id: UUID
    dashboard_name: str
    dashboard_version: int
    generated_at: datetime
    page_count: int = Field(ge=1, le=32)
    widget_count: int = Field(ge=0, le=MAX_WIDGETS)
    export_version: Literal["phase12-v1"] = "phase12-v1"


class VisualizationExport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset_id: UUID
    generated_at: datetime
    page_count: int = Field(ge=1, le=32)
    chart_count: int = Field(ge=0, le=100)
    export_version: Literal["visualizations-pdf-v1"] = "visualizations-pdf-v1"


class FullReportExport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dataset_id: UUID
    report_id: str
    generated_at: datetime
    page_count: int = Field(ge=1, le=32)
    export_version: Literal["full-report-pdf-v1"] = "full-report-pdf-v1"


@dataclass(frozen=True)
class Placement:
    widget_id: str
    chart: ChartSpec
    page: int
    x: float
    top: float
    width: float
    height: float
    title: str | None = None
    border_color: str | None = None
    background_color: str | None = None
    colors: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ExportFile:
    metadata: DashboardExport
    filename: str
    content: bytes


@dataclass(frozen=True)
class VisualizationExportFile:
    metadata: VisualizationExport
    filename: str
    content: bytes


@dataclass(frozen=True)
class FullReportExportFile:
    metadata: FullReportExport
    filename: str
    content: bytes
