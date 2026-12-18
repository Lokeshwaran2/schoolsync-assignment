from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.exceptions import ProblemError
from app.domain.joins import compute_join_metrics
from app.repositories import version_repo
from app.schemas.requests import ColumnSchema, ColumnType, JoinCheckRequest, JoinSide
from app.schemas.responses import JoinCheckResponse


def _resolve_join_side(
    db: Session, tenant_id: str, side: JoinSide
) -> tuple[str, ColumnSchema]:
    if side.version is not None:
        ver = version_repo.get_version(db, tenant_id, side.dataset, side.version)
        if ver is None:
            raise ProblemError(
                status=404,
                code="version_not_found",
                title="Version Not Found",
                detail=f"Version {side.version} of dataset '{side.dataset}' was not found.",
            )
    else:
        ver = version_repo.get_default_built_version(db, tenant_id, side.dataset)
        if ver is None:
            versions = version_repo.list_versions(db, tenant_id, side.dataset)
            if not versions:
                raise ProblemError(
                    status=404,
                    code="dataset_not_found",
                    title="Dataset Not Found",
                    detail=f"Dataset '{side.dataset}' has no saved versions.",
                )
            raise ProblemError(
                status=409,
                code="not_built",
                title="Version Not Built",
                detail=f"Dataset '{side.dataset}' has no completed build.",
            )

    if ver.active_build_id is None:
        raise ProblemError(
            status=409,
            code="not_built",
            title="Version Not Built",
            detail=f"Version {ver.version} of dataset '{side.dataset}' has no completed build.",
        )

    columns = [ColumnSchema.model_validate(c) for c in ver.columns]
    col = next((c for c in columns if c.meaning == side.column), None)
    if col is None:
        raise ProblemError(
            status=422,
            code="column_not_in_version",
            title="Column Not In Version",
            detail=(
                f"Column '{side.column.value}' is not present in "
                f"'{side.dataset}' version {ver.version}."
            ),
        )
    return ver.active_build_id, col


def check_join_safety(
    db: Session,
    tenant_id: str,
    req: JoinCheckRequest,
) -> JoinCheckResponse:
    left_build_id, left_col = _resolve_join_side(db, tenant_id, req.left)
    right_build_id, right_col = _resolve_join_side(db, tenant_id, req.right)

    if left_col.type != right_col.type:
        raise ProblemError(
            status=422,
            code="incompatible_join_types",
            title="Incompatible Join Types",
            detail=(
                f"Cannot join '{req.left.column.value}' ({left_col.type.value}) "
                f"with '{req.right.column.value}' ({right_col.type.value})."
            ),
        )

    key_expr_l = "(data ->> :left_col)::numeric" if left_col.type == ColumnType.decimal else "data ->> :left_col"
    key_expr_r = "(data ->> :right_col)::numeric" if right_col.type == ColumnType.decimal else "data ->> :right_col"

    row = db.execute(
        text(
            f"""
            WITH l AS (
                SELECT {key_expr_l} AS k, COUNT(*) AS cnt
                FROM clean_records
                WHERE build_id = :left_build_id AND data ->> :left_col IS NOT NULL
                GROUP BY 1
            ),
            r AS (
                SELECT {key_expr_r} AS k, COUNT(*) AS cnt
                FROM clean_records
                WHERE build_id = :right_build_id AND data ->> :right_col IS NOT NULL
                GROUP BY 1
            )
            SELECT
                (SELECT COUNT(*) FROM clean_records WHERE build_id = :left_build_id) AS left_rows,
                (SELECT COUNT(*) FROM clean_records WHERE build_id = :right_build_id) AS right_rows,
                COALESCE((SELECT SUM(cnt) FROM l), 0)::bigint AS left_non_empty,
                COALESCE((SELECT BOOL_AND(cnt = 1) FROM l), true) AS left_unique,
                COALESCE((SELECT BOOL_AND(cnt = 1) FROM r), true) AS right_unique,
                COALESCE((SELECT SUM(l.cnt) FROM l JOIN r ON l.k = r.k), 0)::bigint AS left_matched,
                EXISTS(SELECT 1 FROM l JOIN r ON l.k = r.k WHERE r.cnt > 1) AS double_counts
            """
        ),
        {
            "left_build_id": left_build_id,
            "right_build_id": right_build_id,
            "left_col": req.left.column.value,
            "right_col": req.right.column.value,
        },
    ).one()

    return compute_join_metrics(
        left_rows=int(row[0]),
        right_rows=int(row[1]),
        left_non_empty_rows=int(row[2]),
        left_unique=bool(row[3]),
        right_unique=bool(row[4]),
        left_matched_rows=int(row[5]),
        double_counts=bool(row[6]),
    )
