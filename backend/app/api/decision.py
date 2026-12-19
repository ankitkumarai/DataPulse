"""Read-only cleaning plan endpoint."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from backend.app.decision.models import CleaningPlan
from backend.app.decision.service import CleaningDecisionService

router = APIRouter(prefix="/datasets", tags=["cleaning decisions"])


def get_decision_service(request: Request) -> CleaningDecisionService:
    return cast(CleaningDecisionService, request.app.state.decision_service)


@router.get("/{dataset_id}/cleaning-plan", response_model=CleaningPlan)
def cleaning_plan(
    dataset_id: UUID, service: Annotated[CleaningDecisionService, Depends(get_decision_service)]
) -> CleaningPlan:
    return service.plan(dataset_id)
