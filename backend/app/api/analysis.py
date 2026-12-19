"""Thin read-only EDA endpoint; no implicit cleaning."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from backend.app.analysis.models import EDAReport
from backend.app.analysis.service import EDAService

router = APIRouter(prefix="/datasets", tags=["analysis"])


def get_eda_service(request: Request) -> EDAService:
    return cast(EDAService, request.app.state.eda_service)


@router.get("/{dataset_id}/eda", response_model=EDAReport)
def dataset_eda(
    dataset_id: UUID, service: Annotated[EDAService, Depends(get_eda_service)]
) -> EDAReport:
    return service.analyze(dataset_id)
