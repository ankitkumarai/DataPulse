"""Thin HTTP adapters for the ingestion service."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.models import DatasetMetadata, DatasetPreview
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.errors import ProfileInputError
from backend.app.profiling.models import DatasetProfile
from backend.app.profiling.service import ProfilingService
from backend.app.quality.models import DatasetQualityReport
from backend.app.quality.service import QualityService

router = APIRouter(prefix="/datasets", tags=["datasets"])


def get_dataset_service(request: Request) -> DatasetService:
    return cast(DatasetService, request.app.state.dataset_service)


Service = Annotated[DatasetService, Depends(get_dataset_service)]


async def ingestion_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, IngestionError):
        raise exc
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": {"code": exc.code, "message": exc.message}},
    )


@router.post("/upload", response_model=DatasetMetadata, status_code=201)
def upload_dataset(service: Service, file: Annotated[UploadFile, File()]) -> DatasetMetadata:
    try:
        return service.ingest(file.file, file.filename)
    finally:
        file.file.close()


@router.get("", response_model=list[DatasetMetadata])
def list_datasets(service: Service) -> list[DatasetMetadata]:
    return list(service.list())


@router.get("/{dataset_id}", response_model=DatasetMetadata)
def get_dataset(dataset_id: UUID, service: Service) -> DatasetMetadata:
    return service.get(dataset_id)


@router.get("/{dataset_id}/preview", response_model=DatasetPreview)
def preview_dataset(dataset_id: UUID, service: Service) -> DatasetPreview:
    return service.preview(dataset_id)


@router.delete("/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: UUID, service: Service) -> Response:
    service.delete(dataset_id)
    return Response(status_code=204)


def get_profiling_service(request: Request) -> ProfilingService:
    return cast(ProfilingService, request.app.state.profiling_service)


async def profile_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ProfileInputError):
        raise exc
    return JSONResponse(
        status_code=422,
        content={"detail": {"code": "unsupported_profile_data", "message": str(exc)}},
    )


@router.get("/{dataset_id}/profile", response_model=DatasetProfile)
def profile_dataset(
    dataset_id: UUID,
    service: Annotated[ProfilingService, Depends(get_profiling_service)],
) -> DatasetProfile:
    return service.profile(dataset_id)


def get_quality_service(request: Request) -> QualityService:
    return cast(QualityService, request.app.state.quality_service)


@router.get("/{dataset_id}/quality", response_model=DatasetQualityReport)
def assess_dataset_quality(
    dataset_id: UUID,
    service: Annotated[QualityService, Depends(get_quality_service)],
) -> DatasetQualityReport:
    return service.assess(dataset_id)
