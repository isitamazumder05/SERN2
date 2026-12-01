from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from app.database.connection import get_db
from app.models.emergency import Emergency
from app.schemas.emergency import (
    EmergencyResponse,
    EmergencyStatusUpdate,
    EmergencyHospitalAssign,
)
from app.services.dispatch_service import DispatchService
from app.services.emergency_service import EmergencyService
from app.services.handover_service import _resolve_ambulance_scope_id, _resolve_hospital_scope_id
from app.services.websocket_manager import ws_manager
from app.services.audit_service import AuditService
from app.routes.auth import require_roles

router = APIRouter(prefix="/emergencies", tags=["Emergencies"])


def _assert_emergency_access(db: Session, auth: dict, emergency: Emergency) -> None:
    role = auth.get("role")
    if role == "Administrator":
        return
    if role == "Ambulance Staff":
        amb_id = _resolve_ambulance_scope_id(db, auth)
        if amb_id is None or emergency.assigned_ambulance_id != amb_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: You are only authorized to access emergencies assigned to your ambulance unit.",
            )
        return
    if role == "Hospital Staff":
        hosp_id = _resolve_hospital_scope_id(db, auth)
        if hosp_id is None or emergency.hospital_id != hosp_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: You are only authorized to access emergencies routed to your hospital.",
            )
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")


@router.get("", response_model=List[EmergencyResponse])
def list_emergencies(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status"),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """List emergency cases strictly scoped to authenticated role and ownership."""
    query = db.query(Emergency)
    role = _auth.get("role")
    if role == "Ambulance Staff":
        amb_id = _resolve_ambulance_scope_id(db, _auth)
        if amb_id is None:
            return []
        query = query.filter(Emergency.assigned_ambulance_id == amb_id)
    elif role == "Hospital Staff":
        hosp_id = _resolve_hospital_scope_id(db, _auth)
        if hosp_id is None:
            return []
        query = query.filter(Emergency.hospital_id == hosp_id)

    if status_filter:
        query = query.filter(Emergency.status == status_filter.upper())
    return query.order_by(Emergency.id.desc()).all()


@router.get("/{emergency_id}", response_model=EmergencyResponse)
def get_emergency(
    emergency_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve an emergency by ID subject to role and ownership checks."""
    emergency = db.query(Emergency).filter(Emergency.id == emergency_id).first()
    if not emergency:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Emergency with ID {emergency_id} not found."
        )
    _assert_emergency_access(db, _auth, emergency)
    return emergency


@router.patch("/{emergency_id}/status", response_model=EmergencyResponse)
def update_emergency_status(
    emergency_id: int,
    payload: EmergencyStatusUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """
    Explicitly update active emergency status (e.g. EN_ROUTE, AT_SCENE, TRANSPORTING).
    Direct COMPLETED transitions are blocked here; use /api/v1/emergencies/{id}/handover.
    """
    existing = db.query(Emergency).filter(Emergency.id == emergency_id).first()
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Emergency with ID {emergency_id} not found.",
        )
    _assert_emergency_access(db, _auth, existing)

    req_status = payload.status.strip().upper()
    if req_status == "COMPLETED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Direct completion via legacy status endpoint is disabled. Use POST /api/v1/emergencies/{id}/handover after hospital acceptance and AT_HOSPITAL arrival.",
        )
    if req_status == "CANCELLED" and _auth.get("role") != "Administrator":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can cancel an active emergency.",
        )

    try:
        updated = EmergencyService.update_status(
            db=db,
            emergency_id=emergency_id,
            new_status=req_status,
            notes=payload.notes,
        )
        AuditService.record(
            db,
            action="EMERGENCY_STATUS_UPDATED",
            entity_type="emergency",
            entity_id=updated.id,
            actor=_auth,
            after_state={"status": updated.status},
            reason=payload.notes,
            commit=True,
        )
        resp = EmergencyResponse.model_validate(updated)
        ws_manager.broadcast_sync("EMERGENCY_STATUS_UPDATED", resp.model_dump(), db=db)
        return resp
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/{emergency_id}/route-preview")
def get_pre_dispatch_routes(
    emergency_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Calculate candidate routes for an authorized emergency."""
    existing = db.query(Emergency).filter(Emergency.id == emergency_id).first()
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Emergency #{emergency_id} not found.",
        )
    _assert_emergency_access(db, _auth, existing)
    try:
        return DispatchService.calculate_pre_dispatch_routes(db, emergency_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/{emergency_id}/dispatch")
def dispatch_ambulance(
    emergency_id: int,
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Retired legacy auto-dispatch endpoint (M6 S-06)."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy direct Haversine dispatch is retired. Use Administrator dispatch approval and OSM assignment via /api/v1/incidents/{id}/approve-dispatch and /api/v1/assignments.",
    )


@router.post("/{emergency_id}/complete")
def complete_emergency(
    emergency_id: int,
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retired legacy completion endpoint (M6 S-02 / S-06)."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy emergency completion endpoint is retired. Use POST /api/v1/emergencies/{id}/handover after hospital acceptance and AT_HOSPITAL arrival.",
    )


@router.post("/{emergency_id}/cancel", response_model=EmergencyResponse)
def cancel_emergency(
    emergency_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Cancel an active emergency, resetting assigned ambulance availability."""
    try:
        updated = EmergencyService.update_status(db, emergency_id, "CANCELLED")
        AuditService.record(
            db,
            action="EMERGENCY_CANCELLED",
            entity_type="emergency",
            entity_id=updated.id,
            actor=_auth,
            after_state={"status": updated.status},
            commit=True,
        )
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/{emergency_id}/assign-hospital", response_model=EmergencyResponse)
def assign_hospital_to_emergency(
    emergency_id: int,
    payload: EmergencyHospitalAssign,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Assign or re-route destination hospital for an emergency (Administrator only)."""
    try:
        updated = EmergencyService.assign_hospital(db, emergency_id, payload.hospital_id)
        AuditService.record(
            db,
            action="EMERGENCY_HOSPITAL_ASSIGNED",
            entity_type="emergency",
            entity_id=updated.id,
            actor=_auth,
            after_state={
                "hospital_id": updated.hospital_id,
                "hospital_acceptance_status": updated.hospital_acceptance_status,
            },
            commit=True,
        )
        resp = EmergencyResponse.model_validate(updated)
        ws_manager.broadcast_sync("HOSPITAL_ASSIGNED", resp.model_dump(), db=db)
        return resp
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

