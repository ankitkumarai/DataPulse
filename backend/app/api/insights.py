"""Read-only original-dataset insights with optional narrative fallback."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from backend.app.insights.models import InsightReport
from backend.app.insights.service import InsightService

router = APIRouter(prefix="/datasets", tags=["insights"])


def get_insight_service(request: Request) -> InsightService:
    return cast(InsightService, request.app.state.insight_service)


@router.get("/{dataset_id}/insights", response_model=InsightReport)
async def dataset_insights(
    dataset_id: UUID, service: Annotated[InsightService, Depends(get_insight_service)]
) -> InsightReport:
    return await service.generate(dataset_id)
