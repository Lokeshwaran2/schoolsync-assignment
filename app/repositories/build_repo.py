from __future__ import annotations

import uuid

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.models.tables import BuildJobModel, CleanRecordModel, RejectedRecordModel


def create_job(db: Session, tenant_id: str, dataset: str, version: int) -> BuildJobModel:
    job = BuildJobModel(
        id=f"job_{uuid.uuid4().hex[:16]}",
        tenant_id=tenant_id,
        dataset=dataset,
        version=version,
        status="queued",
    )
    db.add(job)
    db.flush()
    return job


def get_job(db: Session, tenant_id: str, job_id: str) -> BuildJobModel | None:
    stmt = select(BuildJobModel).where(
        BuildJobModel.id == job_id,
        BuildJobModel.tenant_id == tenant_id,
    )
    return db.execute(stmt).scalar_one_or_none()


def fetch_clean_rows_page(
    db: Session,
    build_id: str,
    limit: int,
    cursor: tuple[str, int] | None,
) -> list[tuple[str, int, dict]]:
    if cursor is None:
        sql = text(
            "SELECT source_file, source_row, data "
            "FROM clean_records "
            "WHERE build_id = :build_id "
            "ORDER BY source_file ASC, source_row ASC "
            "LIMIT :limit"
        )
        params = {"build_id": build_id, "limit": limit}
    else:
        sql = text(
            "SELECT source_file, source_row, data "
            "FROM clean_records "
            "WHERE build_id = :build_id "
            "  AND (source_file, source_row) > (:c_file, :c_row) "
            "ORDER BY source_file ASC, source_row ASC "
            "LIMIT :limit"
        )
        params = {
            "build_id": build_id,
            "c_file": cursor[0],
            "c_row": cursor[1],
            "limit": limit,
        }
    return [(r[0], r[1], r[2]) for r in db.execute(sql, params)]


def fetch_rejected_page(
    db: Session,
    build_id: str,
    limit: int,
    cursor: tuple[str, int, str] | None,
) -> list[tuple[str, int, str | None, str | None, str]]:
    if cursor is None:
        sql = text(
            "SELECT source_file, source_row, column_name, raw_value, reason "
            "FROM rejected_records "
            "WHERE build_id = :build_id "
            "ORDER BY source_file ASC, source_row ASC, COALESCE(column_name, '') ASC "
            "LIMIT :limit"
        )
        params = {"build_id": build_id, "limit": limit}
    else:
        sql = text(
            "SELECT source_file, source_row, column_name, raw_value, reason "
            "FROM rejected_records "
            "WHERE build_id = :build_id "
            "  AND (source_file, source_row, COALESCE(column_name, '')) > (:c_file, :c_row, :c_col) "
            "ORDER BY source_file ASC, source_row ASC, COALESCE(column_name, '') ASC "
            "LIMIT :limit"
        )
        params = {
            "build_id": build_id,
            "c_file": cursor[0],
            "c_row": cursor[1],
            "c_col": cursor[2],
            "limit": limit,
        }
    return [(r[0], r[1], r[2], r[3], r[4]) for r in db.execute(sql, params)]


def delete_superseded_build_data(
    db: Session, tenant_id: str, dataset: str, version: int, keep_build_id: str
) -> None:
    """Remove clean/rejected rows from previous builds of the same version after atomic swap."""
    db.execute(
        delete(CleanRecordModel).where(
            CleanRecordModel.tenant_id == tenant_id,
            CleanRecordModel.dataset == dataset,
            CleanRecordModel.version == version,
            CleanRecordModel.build_id != keep_build_id,
        )
    )
    db.execute(
        delete(RejectedRecordModel).where(
            RejectedRecordModel.tenant_id == tenant_id,
            RejectedRecordModel.dataset == dataset,
            RejectedRecordModel.version == version,
            RejectedRecordModel.build_id != keep_build_id,
        )
    )
