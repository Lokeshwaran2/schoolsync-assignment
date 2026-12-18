from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.security import get_current_tenant, validate_dataset_name
from app.database.connection import get_db
from app.schemas.requests import BuildRequest
from app.schemas.responses import (
    BuildAcceptedResponse,
    JobResponse,
    RejectedPageResponse,
    RowsPageResponse,
)
from app.services import build_service

router = APIRouter(prefix="/v1/tenants/{tenant}", tags=["builds"])


@router.post(
    "/datasets/{dataset}/builds",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=BuildAcceptedResponse,
)
def start_build(
    payload: BuildRequest,
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> BuildAcceptedResponse:
    return build_service.start_build(db, tenant_id, dataset, payload.version)


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(
    job_id: str,
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> JobResponse:
    return build_service.get_job_status(db, tenant_id, job_id)


@router.get("/datasets/{dataset}/rows", response_model=RowsPageResponse)
def get_rows(
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    version: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=1000),
    cursor: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RowsPageResponse:
    return build_service.get_clean_rows(db, tenant_id, dataset, version, limit, cursor)


@router.get("/datasets/{dataset}/rejected", response_model=RejectedPageResponse)
def get_rejected(
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    version: int = Query(..., ge=1),
    limit: int = Query(default=100, ge=1, le=1000),
    cursor: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RejectedPageResponse:
    return build_service.get_rejected_rows(db, tenant_id, dataset, version, limit, cursor)
