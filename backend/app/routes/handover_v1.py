from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.services.handover_service import (
    HandoverConflictError,
    HandoverNotFoundError,
    HandoverPermissionError,
    HandoverService,
)

router = APIRouter(prefix="/emergencies", tags=["Missions & Hospital Handover v1"])


class HospitalAcceptRequest(BaseModel):
    notes: Optional[str] = Field(None, max_length=500)


class HospitalRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class HandoverConfirmRequest(BaseModel):
    notes: Optional[str] = Field(None, max_length=500)


def _handle_handover_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HandoverNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, HandoverPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, HandoverConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/incoming")
def list_incoming_hospital_cases(
    hospital_id: Optional[int] = Query(None, ge=1),
    include_completed: bool = Query(True),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Hospital Staff", "Administrator")),
):
    """List incoming ambulance/patient cases scoped to Hospital Staff's own hospital (or all for Administrator)."""
    try:
        items = HandoverService.list_incoming_for_hospital(
            db,
            actor=_auth,
            hospital_id=hospital_id,
            include_completed=include_completed,
        )
        return {"items": items, "total": len(items)}
    except Exception as exc:
        raise _handle_handover_error(exc)


@router.get("/my-missions")
def list_my_ambulance_missions(
    include_completed: bool = Query(True),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Ambulance Staff", "Administrator")),
):
    """List missions assigned to Ambulance Staff's own ambulance unit (or all assigned for Administrator)."""
    try:
        items = HandoverService.list_missions_for_ambulance(
            db,
            actor=_auth,
            include_completed=include_completed,
        )
        return {"items": items, "total": len(items)}
    except Exception as exc:
        raise _handle_handover_error(exc)


@router.post("/{emergency_id}/hospital-accept")
def accept_incoming_patient(
    emergency_id: int,
    payload: HospitalAcceptRequest = HospitalAcceptRequest(),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Hospital Staff", "Administrator")),
):
    """Explicitly accept an incoming emergency patient for the staff member's own hospital."""
    try:
        return HandoverService.accept_incoming_patient(
            db,
            emergency_id=emergency_id,
            notes=payload.notes,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_handover_error(exc)


@router.post("/{emergency_id}/hospital-reject")
def reject_incoming_patient(
    emergency_id: int,
    payload: HospitalRejectRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Hospital Staff", "Administrator")),
):
    """
    Explicitly reject an incoming hospital routing request with a mandatory reason.
    Clears hospital routing so an Administrator can re-route without completing or cancelling the incident.
    """
    try:
        return HandoverService.reject_incoming_patient(
            db,
            emergency_id=emergency_id,
            reason=payload.reason,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_handover_error(exc)


@router.post("/{emergency_id}/handover")
def confirm_patient_handover(
    emergency_id: int,
    payload: HandoverConfirmRequest = HandoverConfirmRequest(),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Hospital Staff", "Administrator")),
):
    """
    Confirm explicit physical patient handover (requires Hospital ACCEPTED + Ambulance AT_HOSPITAL).
    Marks emergency COMPLETED, resolves linked incident, completes active assignment, and frees unit if no other active assignment exists.
    """
    try:
        return HandoverService.confirm_handover(
            db,
            emergency_id=emergency_id,
            notes=payload.notes,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_handover_error(exc)
