from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.exceptions import ProblemError
from app.models.tables import DatasetStateModel
from app.repositories import build_repo, version_repo
from app.schemas.requests import ColumnSchema, ColumnType
from app.schemas.responses import ActivateResponse
from app.workers.build_worker import run_build_job

NUMERIC_TYPES = frozenset({ColumnType.integer, ColumnType.decimal})


def activate_version(
    db: Session,
    tenant_id: str,
    dataset: str,
    version: int,
) -> ActivateResponse:
    """Build if needed, verify safety invariants, and atomically switch active version."""
    ver = version_repo.get_version(db, tenant_id, dataset, version)
    if ver is None:
        raise ProblemError(
            status=404,
            code="version_not_found",
            title="Version Not Found",
            detail=f"Version {version} of dataset '{dataset}' was not found.",
        )

    state = version_repo.get_dataset_state(db, tenant_id, dataset)
    if state is not None and state.active_version == version:
        return ActivateResponse(dataset=dataset, active_version=version)

    # Build synchronously if not yet built; readers stay on current active_version
    if ver.active_build_id is None:
        job = build_repo.create_job(db, tenant_id, dataset, version)
        db.commit()
        run_build_job(job.id)
        db.expire_all()
        ver = version_repo.get_version(db, tenant_id, dataset, version)
        if ver is None or ver.active_build_id is None:
            raise ProblemError(
                status=409,
                code="activation_build_failed",
                title="Activation Build Failed",
                detail=f"Failed to build version {version} of dataset '{dataset}'.",
            )

    version_repo.acquire_dataset_lock(db, tenant_id, dataset)
    state = version_repo.get_dataset_state(db, tenant_id, dataset)
    if state is not None and state.active_version == version:
        return ActivateResponse(dataset=dataset, active_version=version)

    if state is not None and state.active_version is not None:
        old_ver = version_repo.get_version(db, tenant_id, dataset, state.active_version)
        if old_ver is not None and old_ver.active_build_id is not None:
            lost = db.execute(
                text(
                    """
                    SELECT 1
                    FROM clean_records old_cr
                    WHERE old_cr.build_id = :old_build_id
                      AND NOT EXISTS (
                          SELECT 1 FROM clean_records new_cr
                          WHERE new_cr.build_id = :new_build_id
                            AND new_cr.source_file = old_cr.source_file
                            AND new_cr.source_row = old_cr.source_row
                      )
                    LIMIT 1
                    """
                ),
                {
                    "old_build_id": old_ver.active_build_id,
                    "new_build_id": ver.active_build_id,
                },
            ).first()
            if lost is not None:
                raise ProblemError(
                    status=409,
                    code="activation_loses_rows",
                    title="Activation Refused",
                    detail=(
                        f"Version {version} rejects rows that were loaded by "
                        f"active version {old_ver.version}."
                    ),
                )

            old_cols = {
                c.meaning.value: c
                for c in (ColumnSchema.model_validate(x) for x in old_ver.columns)
            }
            new_cols = {
                c.meaning.value: c
                for c in (ColumnSchema.model_validate(x) for x in ver.columns)
            }
            for meaning, old_c in old_cols.items():
                new_c = new_cols.get(meaning)
                if new_c and old_c.type in NUMERIC_TYPES and new_c.type in NUMERIC_TYPES:
                    sums = db.execute(
                        text(
                            """
                            SELECT
                                COALESCE(SUM((old_cr.data ->> :col)::numeric), 0),
                                COALESCE(SUM((new_cr.data ->> :col)::numeric), 0)
                            FROM clean_records old_cr
                            JOIN clean_records new_cr
                              ON new_cr.build_id = :new_build_id
                             AND new_cr.source_file = old_cr.source_file
                             AND new_cr.source_row = old_cr.source_row
                            WHERE old_cr.build_id = :old_build_id
                            """
                        ),
                        {
                            "old_build_id": old_ver.active_build_id,
                            "new_build_id": ver.active_build_id,
                            "col": meaning,
                        },
                    ).one()
                    if sums[0] != sums[1]:
                        raise ProblemError(
                            status=409,
                            code="activation_totals_mismatch",
                            title="Activation Refused",
                            detail=(
                                f"Sum of '{meaning}' changed between version "
                                f"{old_ver.version} and {version}."
                            ),
                        )

    if state is None:
        state = DatasetStateModel(
            tenant_id=tenant_id,
            dataset=dataset,
            active_version=version,
            previous_version=None,
        )
        db.add(state)
    else:
        state.previous_version = state.active_version
        state.active_version = version

    db.commit()
    return ActivateResponse(dataset=dataset, active_version=version)


def rollback_version(
    db: Session,
    tenant_id: str,
    dataset: str,
    version: int,
) -> ActivateResponse:
    """Atomically roll back from the given active version to the previously active one."""
    ver = version_repo.get_version(db, tenant_id, dataset, version)
    if ver is None:
        raise ProblemError(
            status=404,
            code="version_not_found",
            title="Version Not Found",
            detail=f"Version {version} of dataset '{dataset}' was not found.",
        )

    version_repo.acquire_dataset_lock(db, tenant_id, dataset)
    state = version_repo.get_dataset_state(db, tenant_id, dataset)
    if state is None or state.active_version != version or state.previous_version is None:
        raise ProblemError(
            status=409,
            code="cannot_rollback",
            title="Rollback Refused",
            detail=f"Version {version} is not the active version with a previous version to roll back to.",
        )

    target = state.previous_version
    state.previous_version = state.active_version
    state.active_version = target
    db.commit()
    return ActivateResponse(dataset=dataset, active_version=target)
