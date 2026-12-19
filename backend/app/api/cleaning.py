"""Limited explicit-cleaning API returning metadata/audit only."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.app.cleaning.errors import CleaningError
from backend.app.cleaning.models import CleaningPlan, CleaningResult
from backend.app.cleaning.service import CleaningService

router = APIRouter(prefix="/datasets", tags=["cleaning"])


def get_cleaning_service(request: Request) -> CleaningService:
    return cast(CleaningService, request.app.state.cleaning_service)


async def cleaning_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, CleaningError):
        raise exc
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": exc.code,
                "message": exc.message,
                "operation_id": exc.operation_id,
                "completed_audit": [record.model_dump(mode="json") for record in exc.audit_log],
                "result_committed": False,
            }
        },
    )


@router.post("/{dataset_id}/clean", response_model=CleaningResult)
def clean_dataset(
    dataset_id: UUID,
    plan: CleaningPlan,
    service: Annotated[CleaningService, Depends(get_cleaning_service)],
) -> CleaningResult:
    return service.clean(dataset_id, plan).metadata
