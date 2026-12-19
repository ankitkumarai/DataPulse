"""Read-only visualization route and safe error adapter."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.app.visualization.errors import VisualizationError
from backend.app.visualization.models import VisualizationReport
from backend.app.visualization.service import VisualizationService

router = APIRouter(prefix="/datasets", tags=["visualizations"])


def get_visualization_service(request: Request) -> VisualizationService:
    return cast(VisualizationService, request.app.state.visualization_service)


async def visualization_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, VisualizationError):
        raise exc
    return JSONResponse(
        status_code=422, content={"detail": {"code": exc.code, "message": exc.message}}
    )


@router.get("/{dataset_id}/visualizations", response_model=VisualizationReport)
def dataset_visualizations(
    dataset_id: UUID, service: Annotated[VisualizationService, Depends(get_visualization_service)]
) -> VisualizationReport:
    return service.generate(dataset_id)
