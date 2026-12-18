from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import get_current_tenant
from app.database.connection import get_db
from app.schemas.requests import JoinCheckRequest
from app.schemas.responses import JoinCheckResponse
from app.services import join_service

router = APIRouter(prefix="/v1/tenants/{tenant}/joins", tags=["joins"])


@router.post("/check", response_model=JoinCheckResponse)
def check_join(
    payload: JoinCheckRequest,
    tenant_id: str = Depends(get_current_tenant),
    db: Session = Depends(get_db),
) -> JoinCheckResponse:
    return join_service.check_join_safety(db, tenant_id, payload)
