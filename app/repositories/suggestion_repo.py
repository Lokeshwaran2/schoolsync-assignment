from __future__ import annotations

from datetime import datetime, timezone
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.tables import SuggestionModel


def create_suggestion(
    db: Session,
    *,
    tenant_id: str,
    dataset: str,
    columns: list[dict],
    decision: str,
    version: int | None,
    change_type: str | None,
    checks: list[dict],
) -> SuggestionModel:
    sug = SuggestionModel(
        id=f"sug_{uuid.uuid4().hex[:16]}",
        tenant_id=tenant_id,
        dataset=dataset,
        columns=columns,
        original_columns=columns,
        decision=decision,
        version=version,
        change_type=change_type,
        checks=checks,
    )
    db.add(sug)
    db.flush()
    return sug


def get_suggestion(db: Session, tenant_id: str, suggestion_id: str) -> SuggestionModel | None:
    stmt = select(SuggestionModel).where(
        SuggestionModel.id == suggestion_id,
        SuggestionModel.tenant_id == tenant_id,
    )
    return db.execute(stmt).scalar_one_or_none()


def mark_suggestion_approved(
    db: Session,
    sug: SuggestionModel,
    *,
    columns: list[dict],
    version: int,
    change_type: str | None,
    checks: list[dict],
    approved_by: str | None,
) -> SuggestionModel:
    sug.columns = columns
    sug.decision = "approved"
    sug.version = version
    sug.change_type = change_type
    sug.checks = checks
    sug.approved_by = approved_by
    sug.approved_at = datetime.now(timezone.utc)
    db.flush()
    return sug
