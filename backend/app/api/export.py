"""Read-only PDF download endpoints; no client-supplied analytical payload."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from backend.app.export.errors import ExportError
from backend.app.export.service import DashboardExportService

router = APIRouter(prefix="/datasets/{dataset_id}", tags=["pdf-export"])


async def no_body(request: Request) -> None:
    async for chunk in request.stream():
        if chunk:
            raise ExportError(
                "export_invalid_request", "PDF export does not accept a request body.", 400
            )


def service(request: Request) -> DashboardExportService:
    return cast(DashboardExportService, request.app.state.dashboard_export_service)


async def export_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ExportError):
        raise exc
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": {"code": exc.code, "message": exc.message}},
        headers={"Cache-Control": "no-store"},
    )


@router.get(
    "/dashboards/{dashboard_id}/export/pdf",
    response_class=Response,
    dependencies=[Depends(no_body)],
    responses={
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def export_dashboard(
    dataset_id: UUID,
    dashboard_id: UUID,
    exporter: Annotated[DashboardExportService, Depends(service)],
    expected_version: Annotated[int | None, Query(ge=1)] = None,
) -> Response:
    result = exporter.export(dataset_id, dashboard_id, expected_version)
    return Response(
        result.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Export-Page-Count": str(result.metadata.page_count),
            "X-Dashboard-Version": str(result.metadata.dashboard_version),
        },
    )


@router.get(
    "/visualizations/export/pdf",
    response_class=Response,
    dependencies=[Depends(no_body)],
    responses={
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def export_visualizations(
    dataset_id: UUID,
    exporter: Annotated[DashboardExportService, Depends(service)],
) -> Response:
    result = exporter.export_visualizations(dataset_id)
    return Response(
        result.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Export-Page-Count": str(result.metadata.page_count),
            "X-Visualization-Count": str(result.metadata.chart_count),
        },
    )


@router.get(
    "/report/export/pdf",
    response_class=Response,
    dependencies=[Depends(no_body)],
    responses={
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
async def export_full_report(
    dataset_id: UUID,
    exporter: Annotated[DashboardExportService, Depends(service)],
) -> Response:
    result = await exporter.export_report(dataset_id)
    return Response(
        result.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Export-Page-Count": str(result.metadata.page_count),
            "X-Report-Id": result.metadata.report_id,
        },
    )
