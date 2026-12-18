from __future__ import annotations

import re

from fastapi import Depends, Header, Path

from app.core.config import Settings, get_settings
from app.core.exceptions import ProblemError
from app.core.logging import tenant_id_var

DATASET_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
SAFE_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def resolve_api_key(
    x_api_key: str | None = Header(default=None, alias="X-Api-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Validate X-Api-Key and return the authenticated tenant_id."""
    if not x_api_key:
        raise ProblemError(
            status=401,
            code="unauthorized",
            title="Unauthorized",
            detail="Missing X-Api-Key header.",
        )
    key_map = settings.load_tenant_keys()
    tenant = key_map.get(x_api_key)
    if not tenant:
        raise ProblemError(
            status=401,
            code="unauthorized",
            title="Unauthorized",
            detail="Invalid X-Api-Key.",
        )
    return tenant


def get_current_tenant(
    tenant: str = Path(..., description="Tenant identifier in URL path"),
    auth_tenant: str = Depends(resolve_api_key),
) -> str:
    """Enforce centralized tenant isolation.

    Returns 404 (never 403) if the authenticated key does not own the path tenant.
    """
    if tenant != auth_tenant:
        raise ProblemError(
            status=404,
            code="not_found",
            title="Not Found",
            detail=f"Tenant '{tenant}' was not found.",
        )
    tenant_id_var.set(auth_tenant)
    return auth_tenant


def validate_dataset_name(dataset: str) -> str:
    """Validate dataset identifier format to reject hostile or malformed names."""
    if not DATASET_NAME_RE.match(dataset):
        raise ProblemError(
            status=422,
            code="invalid_dataset",
            title="Invalid Dataset Name",
            detail="Dataset name must match ^[a-z][a-z0-9_]{0,62}$.",
        )
    return dataset


def validate_sql_identifier(name: str) -> str:
    """Strictly validate a PostgreSQL identifier before quoting."""
    if not SAFE_SQL_IDENTIFIER_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


def quote_sql_identifier(name: str) -> str:
    """Validate and double-quote a PostgreSQL identifier."""
    safe = validate_sql_identifier(name)
    return '"' + safe.replace('"', '""') + '"'
