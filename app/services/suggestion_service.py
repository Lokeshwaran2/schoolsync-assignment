from __future__ import annotations

from typing import Literal

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.exceptions import ProblemError
from app.domain.schema_diff import compare_schemas
from app.domain.validation import (
    data_checks_passed,
    decide_suggestion,
    validate_suggestion_against_rows,
)
from app.repositories import raw_repo, suggestion_repo, validation_sql, version_repo
from app.schemas.requests import ApprovalRequest, ChangeType, ColumnSchema, SuggestionRequest
from app.schemas.responses import CheckResult, SuggestionResult


def _parse_columns(raw_cols: list[dict]) -> list[ColumnSchema]:
    return [ColumnSchema.model_validate(c) for c in raw_cols]


def submit_suggestion(
    db: Session,
    tenant_id: str,
    req: SuggestionRequest,
) -> SuggestionResult:
    """Validate an AI suggestion against raw_records and save version if approved."""
    if req.tenant_id is not None and req.tenant_id != tenant_id:
        raise ProblemError(
            status=422,
            code="tenant_mismatch",
            title="Tenant Mismatch",
            detail="Request body tenant_id does not match URL tenant.",
        )

    total_rows = raw_repo.count_raw_rows(db, tenant_id, req.dataset)
    if total_rows == 0:
        raise ProblemError(
            status=404,
            code="dataset_not_found",
            title="Dataset Not Found",
            detail=f"Dataset '{req.dataset}' has no raw records for tenant '{tenant_id}'.",
        )

    if total_rows > 5000:
        checks = validation_sql.validate_suggestion_in_db(
            db, tenant_id, req.dataset, req.columns, total_rows
        )
    else:
        rows = raw_repo.fetch_raw_rows(db, tenant_id, req.dataset)
        checks = validate_suggestion_against_rows(req.columns, rows)

    version_repo.acquire_dataset_lock(db, tenant_id, req.dataset)
    latest = version_repo.get_latest_version(db, tenant_id, req.dataset)
    prev_cols = _parse_columns(latest.columns) if latest else None
    diff = compare_schemas(prev_cols, req.columns)

    decision = decide_suggestion(checks, diff)
    saved_version: int | None = None

    cols_json = [c.model_dump(mode="json") for c in req.columns]
    checks_json = [c.model_dump(mode="json") for c in checks]
    change_type_str = diff.change_type.value if diff.change_type else None

    sug = suggestion_repo.create_suggestion(
        db,
        tenant_id=tenant_id,
        dataset=req.dataset,
        columns=cols_json,
        decision=decision,
        version=None,
        change_type=change_type_str,
        checks=checks_json,
    )

    if decision == "approved":
        if diff.change_type is None and latest is not None:
            saved_version = latest.version
        else:
            next_ver = (latest.version + 1) if latest else 1
            ver = version_repo.create_version(
                db,
                tenant_id=tenant_id,
                dataset=req.dataset,
                version=next_ver,
                change_type=change_type_str or ChangeType.first_version.value,
                columns=cols_json,
                diff_summary=diff.summary,
                suggestion_id=sug.id,
            )
            saved_version = ver.version
        sug.version = saved_version

    db.commit()

    return SuggestionResult(
        suggestion_id=sug.id,
        dataset=req.dataset,
        decision=decision,
        version=saved_version,
        change_type=diff.change_type,
        checks=checks,
    )


def get_suggestion_result(
    db: Session,
    tenant_id: str,
    suggestion_id: str,
) -> SuggestionResult:
    sug = suggestion_repo.get_suggestion(db, tenant_id, suggestion_id)
    if sug is None:
        raise ProblemError(
            status=404,
            code="suggestion_not_found",
            title="Suggestion Not Found",
            detail=f"Suggestion '{suggestion_id}' was not found.",
        )
    return SuggestionResult(
        suggestion_id=sug.id,
        dataset=sug.dataset,
        decision=sug.decision,  # type: ignore[arg-type]
        version=sug.version,
        change_type=ChangeType(sug.change_type) if sug.change_type else None,
        checks=[CheckResult.model_validate(c) for c in sug.checks],
    )


def _merge_column_overrides(
    base_cols: list[ColumnSchema],
    req: ApprovalRequest,
) -> list[ColumnSchema]:
    by_name = {c.source_name: c.model_dump(mode="python") for c in base_cols}
    for ov in req.columns:
        if ov.source_name not in by_name:
            raise ProblemError(
                status=422,
                code="unknown_column_override",
                title="Unknown Column Override",
                detail=f"Column '{ov.source_name}' does not exist in the suggestion.",
            )
        target = by_name[ov.source_name]
        updates = ov.model_dump(exclude_unset=True, exclude={"source_name"})
        target.update(updates)

    try:
        merged = [ColumnSchema.model_validate(by_name[c.source_name]) for c in base_cols]
    except ValidationError as exc:
        raise ProblemError(
            status=422,
            code="validation_error",
            title="Validation Error",
            detail=str(exc.errors()[0].get("msg", "Invalid column configuration.")),
        ) from exc

    seen_meanings = set()
    for col in merged:
        if col.meaning in seen_meanings:
            raise ProblemError(
                status=422,
                code="duplicate_meaning",
                title="Duplicate Meaning",
                detail=f"Duplicate meaning '{col.meaning.value}' after applying overrides.",
            )
        seen_meanings.add(col.meaning)

    return merged


def approve_suggestion(
    db: Session,
    tenant_id: str,
    suggestion_id: str,
    req: ApprovalRequest,
) -> SuggestionResult:
    sug = suggestion_repo.get_suggestion(db, tenant_id, suggestion_id)
    if sug is None:
        raise ProblemError(
            status=404,
            code="suggestion_not_found",
            title="Suggestion Not Found",
            detail=f"Suggestion '{suggestion_id}' was not found.",
        )

    if sug.decision == "approved":
        raise ProblemError(
            status=409,
            code="already_approved",
            title="Suggestion Already Approved",
            detail=f"Suggestion '{suggestion_id}' has already been approved.",
        )

    base_cols = _parse_columns(sug.columns)
    merged_cols = _merge_column_overrides(base_cols, req)

    total_rows = raw_repo.count_raw_rows(db, tenant_id, sug.dataset)
    if total_rows > 5000:
        checks = validation_sql.validate_suggestion_in_db(
            db, tenant_id, sug.dataset, merged_cols, total_rows
        )
    else:
        rows = raw_repo.fetch_raw_rows(db, tenant_id, sug.dataset)
        checks = validate_suggestion_against_rows(merged_cols, rows)

    version_repo.acquire_dataset_lock(db, tenant_id, sug.dataset)
    latest = version_repo.get_latest_version(db, tenant_id, sug.dataset)
    prev_cols = _parse_columns(latest.columns) if latest else None
    diff = compare_schemas(prev_cols, merged_cols)

    if not data_checks_passed(checks):
        has_missing_col = any(c.check == "column_exists" and not c.passed for c in checks)
        fail_decision: Literal["rejected", "needs_review"] = (
            "rejected" if has_missing_col else "needs_review"
        )
        result = SuggestionResult(
            suggestion_id=sug.id,
            dataset=sug.dataset,
            decision=fail_decision,
            version=None,
            change_type=diff.change_type,
            checks=checks,
        )
        db.rollback()
        raise ProblemError(
            status=409,
            code="approval_checks_failed",
            title="Approval Checks Failed",
            detail="One or more data checks failed after applying overrides.",
            extra={"result": result.model_dump(mode="json")},
        )

    cols_json = [c.model_dump(mode="json") for c in merged_cols]
    checks_json = [c.model_dump(mode="json") for c in checks]
    change_type_str = diff.change_type.value if diff.change_type else None

    if diff.change_type is None and latest is not None:
        saved_version = latest.version
    else:
        next_ver = (latest.version + 1) if latest else 1
        ver = version_repo.create_version(
            db,
            tenant_id=tenant_id,
            dataset=sug.dataset,
            version=next_ver,
            change_type=change_type_str or ChangeType.first_version.value,
            columns=cols_json,
            diff_summary=diff.summary,
            suggestion_id=sug.id,
        )
        saved_version = ver.version

    suggestion_repo.mark_suggestion_approved(
        db,
        sug,
        columns=cols_json,
        version=saved_version,
        change_type=change_type_str,
        checks=checks_json,
        approved_by=req.approved_by,
    )
    db.commit()

    return SuggestionResult(
        suggestion_id=sug.id,
        dataset=sug.dataset,
        decision="approved",
        version=saved_version,
        change_type=diff.change_type,
        checks=checks,
    )
