from __future__ import annotations

from contextlib import asynccontextmanager
import time
import uuid

from fastapi import FastAPI, Request, Response

from app.api.routers import builds, joins, suggestions, versions
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import (
    configure_logging,
    endpoint_var,
    get_logger,
    request_id_var,
    tenant_id_var,
)
from app.workers.build_worker import shutdown_build_executor

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("SchoolSync service started", extra={"operation": "startup"})
    yield
    shutdown_build_executor()
    logger.info("SchoolSync service stopped", extra={"operation": "shutdown"})


def create_app() -> FastAPI:
    app = FastAPI(
        title="SchoolSync Schema Registry & Clean-Table Service",
        version="1.0.0",
        lifespan=lifespan,
    )
    register_exception_handlers(app)

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-Id") or f"req_{uuid.uuid4().hex[:12]}"
        tok_req = request_id_var.set(req_id)
        tok_ep = endpoint_var.set(f"{request.method} {request.url.path}")
        tok_ten = tenant_id_var.set(None)
        t0 = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-Id"] = req_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            logger.info(
                "HTTP request completed",
                extra={
                    "operation": "http_request",
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            request_id_var.reset(tok_req)
            endpoint_var.reset(tok_ep)
            tenant_id_var.reset(tok_ten)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(suggestions.router)
    app.include_router(versions.router)
    app.include_router(builds.router)
    app.include_router(joins.router)
    return app


app = create_app()
