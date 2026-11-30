from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.audit_log import AuditLog
from app.routes.auth import require_roles
from app.services.audit_service import AuditService

router = APIRouter(prefix="/audits", tags=["Audit Logs"])


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: Optional[str] = None
    actor_email: Optional[str] = None
    actor_role: Optional[str] = None
    action: str
    entity_type: str
    entity_id: str
    before_state: Optional[Dict[str, Any]] = None
    after_state: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: List[AuditLogResponse]
    total: int
    limit: int
    offset: int


@router.get("", response_model=AuditLogListResponse)
def list_audit_logs(
    action: Optional[str] = Query(None),
    entity_type: Optional[str] = Query(None),
    entity_id: Optional[str] = Query(None),
    actor_id: Optional[str] = Query(None),
    actor_role: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    incident_id: Optional[int] = Query(None),
    hospital_id: Optional[int] = Query(None),
    ambulance_id: Optional[int] = Query(None),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Query immutable operational audit logs (Administrator only)."""
    resolved_entity_type = entity_type
    resolved_entity_id = entity_id
    if not resolved_entity_type and not resolved_entity_id:
        if incident_id is not None:
            resolved_entity_type = "incident"
            resolved_entity_id = str(incident_id)
        elif hospital_id is not None:
            resolved_entity_type = "hospital"
            resolved_entity_id = str(hospital_id)
        elif ambulance_id is not None:
            resolved_entity_type = "ambulance"
            resolved_entity_id = str(ambulance_id)

    rows, total = AuditService.query_logs(
        db,
        action=action,
        entity_type=resolved_entity_type,
        entity_id=resolved_entity_id,
        actor_id=actor_id,
        actor_role=actor_role,
        search=search,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=offset,
    )
    return AuditLogListResponse(
        items=[AuditLogResponse.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{audit_id}", response_model=AuditLogResponse)
def get_audit_log_entry(
    audit_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Retrieve a single immutable audit log entry by ID (Administrator only)."""
    entry = db.query(AuditLog).filter(AuditLog.id == audit_id).first()
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit log entry #{audit_id} not found.",
        )
    return AuditLogResponse.model_validate(entry)
