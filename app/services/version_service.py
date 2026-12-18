from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.exceptions import ProblemError
from app.repositories import raw_repo, version_repo
from app.schemas.requests import ChangeType, ColumnSchema
from app.schemas.responses import VersionDetail, VersionListResponse, VersionSummary


def list_dataset_versions(
    db: Session,
    tenant_id: str,
    dataset: str,
) -> VersionListResponse:
    versions = version_repo.list_versions(db, tenant_id, dataset)
    if not versions and not raw_repo.dataset_exists(db, tenant_id, dataset):
        raise ProblemError(
            status=404,
            code="dataset_not_found",
            title="Dataset Not Found",
            detail=f"Dataset '{dataset}' was not found for tenant '{tenant_id}'.",
        )
    return VersionListResponse(
        dataset=dataset,
        versions=[
            VersionSummary(
                version=v.version,
                change_type=ChangeType(v.change_type),
                created_at=v.created_at,
            )
            for v in versions
        ],
    )


def get_dataset_version(
    db: Session,
    tenant_id: str,
    dataset: str,
    version: int,
) -> VersionDetail:
    ver = version_repo.get_version(db, tenant_id, dataset, version)
    if ver is None:
        raise ProblemError(
            status=404,
            code="version_not_found",
            title="Version Not Found",
            detail=f"Version {version} of dataset '{dataset}' was not found.",
        )
    return VersionDetail(
        dataset=dataset,
        version=ver.version,
        change_type=ChangeType(ver.change_type),
        columns=[ColumnSchema.model_validate(c) for c in ver.columns],
        created_at=ver.created_at,
    )
