"""Dataset-scoped, server-authoritative cleaning and download endpoints."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from backend.app.cleaning.export_models import (
    CleanedDownloadQuery,
    CleanedRequest,
    CleaningExecutionResult,
)
from backend.app.cleaning.export_service import MIMES, CleanedExportService

router = APIRouter(prefix="/datasets", tags=["cleaning"])


def get_service(request: Request) -> CleanedExportService:
    return cast(CleanedExportService, request.app.state.cleaned_export_service)


Service = Annotated[CleanedExportService, Depends(get_service)]


@router.get("/{dataset_id}/cleaned", response_model=CleaningExecutionResult)
def cleaned_status(
    dataset_id: UUID, service: Service, response: Response
) -> CleaningExecutionResult:
    response.headers["Cache-Control"] = "no-store"
    return service.status(dataset_id)


@router.post("/{dataset_id}/cleaned", response_model=CleaningExecutionResult)
def prepare_cleaned(
    dataset_id: UUID, body: CleanedRequest, service: Service, response: Response
) -> CleaningExecutionResult:
    response.headers["Cache-Control"] = "no-store"
    return service.execute(dataset_id, body.expected_plan_hash)


@router.get("/{dataset_id}/cleaned/download")
def download_cleaned(
    dataset_id: UUID, query: Annotated[CleanedDownloadQuery, Query()], service: Service
) -> Response:
    data, filename = service.download(dataset_id, query.execution_id, query.format)
    return Response(
        content=data,
        headers={
            "Content-Type": MIMES[query.format],
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
