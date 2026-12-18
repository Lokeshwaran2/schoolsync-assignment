from __future__ import annotations

import base64
import json

from sqlalchemy.orm import Session

from app.core.exceptions import ProblemError
from app.repositories import build_repo, version_repo
from app.schemas.responses import (
    BuildAcceptedResponse,
    JobResponse,
    RejectedItem,
    RejectedPageResponse,
    RowsPageResponse,
)
from app.workers.build_worker import submit_build_job


def _encode_cursor(values: list) -> str:
    raw = json.dumps(values, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str, expected_len: int) -> list:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, list) or len(parsed) != expected_len:
            raise ValueError("Invalid cursor structure")
        return parsed
    except Exception as exc:
        raise ProblemError(
            status=422,
            code="invalid_cursor",
            title="Invalid Cursor",
            detail="The pagination cursor is malformed.",
        ) from exc


def start_build(
    db: Session,
    tenant_id: str,
    dataset: str,
    version: int,
) -> BuildAcceptedResponse:
    ver = version_repo.get_version(db, tenant_id, dataset, version)
    if ver is None:
        raise ProblemError(
            status=404,
            code="version_not_found",
            title="Version Not Found",
            detail=f"Version {version} of dataset '{dataset}' was not found.",
        )

    job = build_repo.create_job(db, tenant_id, dataset, version)
    db.commit()
    submit_build_job(job.id)
    return BuildAcceptedResponse(job_id=job.id)


def get_job_status(db: Session, tenant_id: str, job_id: str) -> JobResponse:
    job = build_repo.get_job(db, tenant_id, job_id)
    if job is None:
        raise ProblemError(
            status=404,
            code="job_not_found",
            title="Job Not Found",
            detail=f"Job '{job_id}' was not found.",
        )
    return JobResponse(
        job_id=job.id,
        dataset=job.dataset,
        version=job.version,
        status=job.status,  # type: ignore[arg-type]
        rows_received=job.rows_received,
        rows_loaded=job.rows_loaded,
        rows_rejected=job.rows_rejected,
        error=job.error,
    )


def get_clean_rows(
    db: Session,
    tenant_id: str,
    dataset: str,
    version: int | None,
    limit: int,
    cursor: str | None,
) -> RowsPageResponse:
    if version is not None:
        ver = version_repo.get_version(db, tenant_id, dataset, version)
        if ver is None:
            raise ProblemError(
                status=404,
                code="version_not_found",
                title="Version Not Found",
                detail=f"Version {version} of dataset '{dataset}' was not found.",
            )
    else:
        ver = version_repo.get_default_built_version(db, tenant_id, dataset)
        if ver is None:
            # Check if dataset has any versions at all
            versions = version_repo.list_versions(db, tenant_id, dataset)
            if not versions:
                raise ProblemError(
                    status=404,
                    code="dataset_not_found",
                    title="Dataset Not Found",
                    detail=f"No versions found for dataset '{dataset}'.",
                )
            raise ProblemError(
                status=409,
                code="not_built",
                title="Version Not Built",
                detail=f"Dataset '{dataset}' has no completed build.",
            )

    if ver.active_build_id is None:
        raise ProblemError(
            status=409,
            code="not_built",
            title="Version Not Built",
            detail=f"Version {ver.version} of dataset '{dataset}' has no completed build.",
        )

    decoded_cursor: tuple[str, int] | None = None
    if cursor:
        parts = _decode_cursor(cursor, 2)
        decoded_cursor = (str(parts[0]), int(parts[1]))

    fetched = build_repo.fetch_clean_rows_page(db, ver.active_build_id, limit + 1, decoded_cursor)
    has_more = len(fetched) > limit
    page = fetched[:limit]

    rows_out = [
        {"source_file": sfile, "source_row": srow, **data}
        for sfile, srow, data in page
    ]
    next_cursor = (
        _encode_cursor([page[-1][0], page[-1][1]]) if has_more and page else None
    )

    return RowsPageResponse(
        dataset=dataset,
        version=ver.version,
        rows=rows_out,
        next_cursor=next_cursor,
    )


def get_rejected_rows(
    db: Session,
    tenant_id: str,
    dataset: str,
    version: int,
    limit: int,
    cursor: str | None,
) -> RejectedPageResponse:
    ver = version_repo.get_version(db, tenant_id, dataset, version)
    if ver is None:
        raise ProblemError(
            status=404,
            code="version_not_found",
            title="Version Not Found",
            detail=f"Version {version} of dataset '{dataset}' was not found.",
        )
    if ver.active_build_id is None:
        raise ProblemError(
            status=409,
            code="not_built",
            title="Version Not Built",
            detail=f"Version {version} of dataset '{dataset}' has no completed build.",
        )

    decoded_cursor: tuple[str, int, str] | None = None
    if cursor:
        parts = _decode_cursor(cursor, 3)
        decoded_cursor = (str(parts[0]), int(parts[1]), str(parts[2]))

    fetched = build_repo.fetch_rejected_page(db, ver.active_build_id, limit + 1, decoded_cursor)
    has_more = len(fetched) > limit
    page = fetched[:limit]

    items = [
        RejectedItem(
            source_file=sfile,
            source_row=srow,
            column=col_name,
            value=raw_val,
            reason=reason,  # type: ignore[arg-type]
        )
        for sfile, srow, col_name, raw_val, reason in page
    ]
    next_cursor = (
        _encode_cursor([page[-1][0], page[-1][1], page[-1][2] or ""])
        if has_more and page
        else None
    )

    return RejectedPageResponse(
        dataset=dataset,
        version=ver.version,
        items=items,
        next_cursor=next_cursor,
    )
