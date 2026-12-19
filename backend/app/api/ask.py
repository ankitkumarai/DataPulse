"""Question-only API with bounded request bodies; never accepts client code or intents."""

from collections.abc import Callable, Coroutine
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from backend.app.ask.models import AskRequest, AskResult
from backend.app.ask.service import AskService


class AskRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[None, None, Response]]:
        original = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 8192:
                    return JSONResponse(
                        status_code=413, content={"detail": "Question payload is too large."}
                    )
                body.extend(chunk)
            request._body = bytes(body)
            response = await original(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return bounded


router = APIRouter(prefix="/datasets/{dataset_id}/ask", tags=["ask"], route_class=AskRoute)


@router.post("", response_model=AskResult)
async def ask(dataset_id: UUID, question: AskRequest, request: Request) -> AskResult:
    return await cast(AskService, request.app.state.ask_service).ask(dataset_id, question)
