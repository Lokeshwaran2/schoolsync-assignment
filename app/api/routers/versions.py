from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import get_current_tenant, validate_dataset_name
from app.database.connection import get_db
from app.schemas.responses import ActivateResponse, VersionDetail, VersionListResponse
from app.services import activation_service, version_service

router = APIRouter(prefix="/v1/tenants/{tenant}/datasets/{dataset}/versions", tags=["versions"])


@router.get("", response_model=VersionListResponse)
def list_versions(
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> VersionListResponse:
    return version_service.list_dataset_versions(db, tenant_id, dataset)


@router.get("/{version}", response_model=VersionDetail)
def get_version(
    version: int,
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> VersionDetail:
    return version_service.get_dataset_version(db, tenant_id, dataset, version)


@router.post("/{version}/activate", response_model=ActivateResponse)
def activate_version(
    version: int,
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> ActivateResponse:
    return activation_service.activate_version(db, tenant_id, dataset, version)


@router.post("/{version}/rollback", response_model=ActivateResponse)
def rollback_version(
    version: int,
    dataset: str = Depends(validate_dataset_name),
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> ActivateResponse:
    return activation_service.rollback_version(db, tenant_id, dataset, version)
