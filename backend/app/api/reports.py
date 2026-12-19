"""Read-only report endpoint and safe typed errors."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.app.reports.errors import ReportError
from backend.app.reports.models import Report
from backend.app.reports.service import ReportService

router = APIRouter(prefix="/datasets", tags=["reports"])


def get_report_service(request: Request) -> ReportService:
    return cast(ReportService, request.app.state.report_service)


async def report_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ReportError):
        raise exc
    return JSONResponse(
        status_code=422, content={"detail": {"code": exc.code, "message": exc.message}}
    )


@router.get("/{dataset_id}/report", response_model=Report)
async def dataset_report(
    dataset_id: UUID, service: Annotated[ReportService, Depends(get_report_service)]
) -> Report:
    return await service.generate(dataset_id)
