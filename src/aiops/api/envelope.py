"""The response shape every endpoint returns, and the handlers that render errors into it."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_VALIDATION_ISSUES = 5


# The response shape every endpoint returns; the status code and `success` always agree
class ApiResponse[T](BaseModel):
    success: bool
    data: T | None = None
    error: str | None = None


# A failed response in the same envelope as a successful one
def error_response(
    status_code: int, message: str, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    body = ApiResponse[None](success=False, error=message)
    return JSONResponse(
        status_code=status_code, content=body.model_dump(), headers=dict(headers or {})
    )


# HTTP errors (raised by routes, unknown route, wrong method) -> the envelope
async def handle_http(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    return error_response(exc.status_code, str(exc.detail), exc.headers)


# Request validation -> 422 listing where each problem is, without echoing the input
async def handle_validation(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    issues = [
        f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
        for err in exc.errors()[:MAX_VALIDATION_ISSUES]
    ]
    return error_response(422, "; ".join(issues) or "invalid request")


# Register the envelope handlers on the app
def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, handle_http)
    app.add_exception_handler(RequestValidationError, handle_validation)
