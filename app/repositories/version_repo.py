from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.tables import DatasetStateModel, SchemaVersionModel


def acquire_dataset_lock(db: Session, tenant_id: str, dataset: str) -> None:
    """Serialize version creation / activation for (tenant_id, dataset) within a transaction."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": f"schoolsync:{tenant_id}:{dataset}"},
    )


def get_latest_version(db: Session, tenant_id: str, dataset: str) -> SchemaVersionModel | None:
    stmt = (
        select(SchemaVersionModel)
        .where(
            SchemaVersionModel.tenant_id == tenant_id,
            SchemaVersionModel.dataset == dataset,
        )
        .order_by(SchemaVersionModel.version.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def list_versions(db: Session, tenant_id: str, dataset: str) -> list[SchemaVersionModel]:
    stmt = (
        select(SchemaVersionModel)
        .where(
            SchemaVersionModel.tenant_id == tenant_id,
            SchemaVersionModel.dataset == dataset,
        )
        .order_by(SchemaVersionModel.version.asc())
    )
    return list(db.execute(stmt).scalars().all())


def get_version(
    db: Session, tenant_id: str, dataset: str, version: int
) -> SchemaVersionModel | None:
    stmt = select(SchemaVersionModel).where(
        SchemaVersionModel.tenant_id == tenant_id,
        SchemaVersionModel.dataset == dataset,
        SchemaVersionModel.version == version,
    )
    return db.execute(stmt).scalar_one_or_none()


def create_version(
    db: Session,
    *,
    tenant_id: str,
    dataset: str,
    version: int,
    change_type: str,
    columns: list[dict],
    diff_summary: dict,
    suggestion_id: str | None,
) -> SchemaVersionModel:
    ver = SchemaVersionModel(
        tenant_id=tenant_id,
        dataset=dataset,
        version=version,
        change_type=change_type,
        columns=columns,
        diff_summary=diff_summary,
        suggestion_id=suggestion_id,
    )
    db.add(ver)
    db.flush()
    return ver


def get_dataset_state(db: Session, tenant_id: str, dataset: str) -> DatasetStateModel | None:
    stmt = select(DatasetStateModel).where(
        DatasetStateModel.tenant_id == tenant_id,
        DatasetStateModel.dataset == dataset,
    )
    return db.execute(stmt).scalar_one_or_none()


def get_default_built_version(
    db: Session, tenant_id: str, dataset: str
) -> SchemaVersionModel | None:
    """Return active_version if set, else highest version with a completed build."""
    state = get_dataset_state(db, tenant_id, dataset)
    if state is not None and state.active_version is not None:
        return get_version(db, tenant_id, dataset, state.active_version)

    stmt = (
        select(SchemaVersionModel)
        .where(
            SchemaVersionModel.tenant_id == tenant_id,
            SchemaVersionModel.dataset == dataset,
            SchemaVersionModel.active_build_id.is_not(None),
        )
        .order_by(SchemaVersionModel.version.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()
