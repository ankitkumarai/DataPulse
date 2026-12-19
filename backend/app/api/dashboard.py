"""Dataset-scoped dashboard REST adapters and bounded JSON request bodies."""

from collections.abc import Callable, Coroutine
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from backend.app.dashboard.errors import DashboardError
from backend.app.dashboard.models import (
    MAX_BODY_BYTES,
    Dashboard,
    DashboardCollection,
    DashboardCreate,
    DashboardUpdate,
)
from backend.app.dashboard.service import DashboardService


class DashboardRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[None, None, Response]]:
        original = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            if request.method in {"POST", "PUT"}:
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_BODY_BYTES:
                        return JSONResponse(
                            status_code=413,
                            content={
                                "detail": {
                                    "code": "dashboard_payload_too_large",
                                    "message": "Dashboard payload is too large.",
                                }
                            },
                        )
                    body.extend(chunk)
                # Populate Starlette's body cache for FastAPI's normal typed parsing.
                request._body = bytes(body)
            return await original(request)

        return bounded


router = APIRouter(
    prefix="/datasets/{dataset_id}/dashboards", tags=["dashboards"], route_class=DashboardRoute
)


def get_service(request: Request) -> DashboardService:
    return cast(DashboardService, request.app.state.dashboard_service)


Service = Annotated[DashboardService, Depends(get_service)]


async def dashboard_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DashboardError):
        raise exc
    return JSONResponse(
        status_code=exc.status_code, content={"detail": {"code": exc.code, "message": exc.message}}
    )


@router.post("", response_model=Dashboard, status_code=201)
def create_dashboard(dataset_id: UUID, config: DashboardCreate, service: Service) -> Dashboard:
    return service.create(dataset_id, config)


@router.get("", response_model=DashboardCollection)
def list_dashboards(dataset_id: UUID, service: Service) -> DashboardCollection:
    return service.list(dataset_id)


@router.get("/{dashboard_id}", response_model=Dashboard)
def get_dashboard(dataset_id: UUID, dashboard_id: UUID, service: Service) -> Dashboard:
    return service.get(dataset_id, dashboard_id)


@router.put("/{dashboard_id}", response_model=Dashboard)
def update_dashboard(
    dataset_id: UUID, dashboard_id: UUID, config: DashboardUpdate, service: Service
) -> Dashboard:
    return service.update(dataset_id, dashboard_id, config)


@router.delete("/{dashboard_id}", status_code=204)
def delete_dashboard(dataset_id: UUID, dashboard_id: UUID, service: Service) -> Response:
    service.delete(dataset_id, dashboard_id)
    return Response(status_code=204)
