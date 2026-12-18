from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.security import get_current_tenant
from app.database.connection import get_db
from app.schemas.requests import ApprovalRequest, SuggestionRequest
from app.schemas.responses import SuggestionResult
from app.services import suggestion_service

router = APIRouter(prefix="/v1/tenants/{tenant}/suggestions", tags=["suggestions"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=SuggestionResult)
def create_suggestion(
    payload: SuggestionRequest,
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> SuggestionResult:
    return suggestion_service.submit_suggestion(db, tenant_id, payload)


@router.get("/{suggestion_id}", response_model=SuggestionResult)
def get_suggestion(
    suggestion_id: str,
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> SuggestionResult:
    return suggestion_service.get_suggestion_result(db, tenant_id, suggestion_id)


@router.post("/{suggestion_id}/approve", response_model=SuggestionResult)
def approve_suggestion(
    suggestion_id: str,
    payload: ApprovalRequest,
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> SuggestionResult:
    return suggestion_service.approve_suggestion(db, tenant_id, suggestion_id, payload)
