from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger, request_id_var

logger = get_logger(__name__)
PROBLEM_MEDIA_TYPE = "application/problem+json"


class ProblemError(Exception):
    """Application error rendered as RFC 9457 application/problem+json."""

    def __init__(
        self,
        status: int,
        code: str,
        title: str,
        detail: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.status = status
        self.type = f"urn:schoolsync:problem:{code}"
        self.title = title
        self.detail = detail
        self.extra = extra or {}
        super().__init__(detail)


def problem_response(
    status: int,
    code: str,
    title: str,
    detail: str,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"urn:schoolsync:problem:{code}",
        "title": title,
        "status": status,
        "detail": detail,
    }
    req_id = request_id_var.get()
    if req_id:
        body["request_id"] = req_id
    if extra:
        body.update(extra)
    return JSONResponse(status_code=status, content=body, media_type=PROBLEM_MEDIA_TYPE)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def handle_problem_error(_request: Request, exc: ProblemError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={
                "type": exc.type,
                "title": exc.title,
                "status": exc.status,
                "detail": exc.detail,
                **({"request_id": request_id_var.get()} if request_id_var.get() else {}),
                **exc.extra,
            },
            media_type=PROBLEM_MEDIA_TYPE,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        messages = []
        for err in errors[:5]:
            loc = ".".join(str(x) for x in err.get("loc", []))
            msg = err.get("msg", "Invalid value")
            messages.append(f"{loc}: {msg}" if loc else msg)
        detail = "; ".join(messages) if messages else "Request validation failed."
        return problem_response(
            status=422,
            code="validation_error",
            title="Validation Error",
            detail=detail,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_map = {
            401: ("unauthorized", "Unauthorized"),
            404: ("not_found", "Not Found"),
            405: ("method_not_allowed", "Method Not Allowed"),
            409: ("conflict", "Conflict"),
            422: ("validation_error", "Validation Error"),
        }
        code, title = code_map.get(exc.status_code, (f"http_{exc.status_code}", "HTTP Error"))
        return problem_response(
            status=exc.status_code,
            code=code,
            title=title,
            detail=str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception", extra={"error": type(exc).__name__})
        return problem_response(
            status=500,
            code="internal_error",
            title="Internal Server Error",
            detail="An unexpected internal error occurred.",
        )
