from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
tenant_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("tenant_id", default=None)
endpoint_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("endpoint", default=None)


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with request and tenant context."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        req_id = getattr(record, "request_id", None) or request_id_var.get()
        tenant_id = getattr(record, "tenant_id", None) or tenant_id_var.get()
        endpoint = getattr(record, "endpoint", None) or endpoint_var.get()

        if req_id is not None:
            payload["request_id"] = req_id
        if tenant_id is not None:
            payload["tenant_id"] = tenant_id
        if endpoint is not None:
            payload["endpoint"] = endpoint

        for field in ("operation", "duration_ms", "status_code", "error"):
            val = getattr(record, field, None)
            if val is not None:
                payload[field] = val

        if record.exc_info and record.levelno >= logging.ERROR:
            payload["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Error"

        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]

    for noisy in ("uvicorn.access", "sqlalchemy.engine"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
