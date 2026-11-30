from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.schemas.hospital import (
    V1HospitalApprovalRequest,
    V1HospitalAssignStaffRequest,
    V1HospitalCapacityHistoryListResponse,
    V1HospitalCapacityUpdate,
    V1HospitalCreate,
    V1HospitalListResponse,
    V1HospitalNetworkListResponse,
    V1HospitalOnboardingRequest,
    V1HospitalResponse,
    V1HospitalUpdate,
)
from app.services.hospital_service import (
    HospitalConflictError,
    HospitalNotFoundError,
    HospitalPermissionError,
    HospitalService,
)

router = APIRouter(prefix="/hospitals", tags=["Hospital Network v1"])


def _handle_hospital_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HospitalNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, HospitalPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, HospitalConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("", response_model=V1HospitalListResponse)
def list_v1_hospitals(
    approval_status: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    availability_status: Optional[str] = Query(None),
    facility: Optional[str] = Query(None),
    stale_only: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """List hospitals (Administrators see full network; Hospital Staff sees only their own hospital)."""
    try:
        rows, total = HospitalService.list_hospitals(
            db,
            actor=_auth,
            approval_status=approval_status,
            is_active=is_active,
            availability_status=availability_status,
            facility=facility,
            stale_only=stale_only,
            search=search,
            limit=limit,
            offset=offset,
        )
        return V1HospitalListResponse(
            items=[HospitalService.serialize_hospital(db, row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.post("/requests", response_model=V1HospitalResponse, status_code=status.HTTP_201_CREATED)
def submit_v1_hospital_onboarding_request(
    payload: V1HospitalOnboardingRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Hospital Staff", "Administrator")),
):
    """Submit a new hospital registration request (starts SUBMITTED & inactive until Administrator approval)."""
    try:
        hosp = HospitalService.submit_onboarding_request(db, payload=payload, actor=_auth)
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.post("", response_model=V1HospitalResponse, status_code=status.HTTP_201_CREATED)
def register_v1_hospital(
    payload: V1HospitalCreate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Register a new hospital in the network (Administrator only)."""
    try:
        hosp = HospitalService.register_hospital(db, payload=payload, actor=_auth)
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.get("/network", response_model=V1HospitalNetworkListResponse)
def list_approved_v1_hospital_network(
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff", "Ambulance Staff")),
):
    """Read-only directory of administrator-approved hospitals (omits private staff info)."""
    items = HospitalService.list_approved_network(db, actor=_auth)
    return V1HospitalNetworkListResponse(items=items, total=len(items))


@router.get("/{hospital_id}", response_model=V1HospitalResponse)
def get_v1_hospital(
    hospital_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """Retrieve a single hospital record subject to hospital ownership controls."""
    try:
        hosp = HospitalService.get_hospital_by_id(db, hospital_id)
        HospitalService.assert_hospital_access(hosp, _auth)
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.patch("/{hospital_id}", response_model=V1HospitalResponse)
def update_v1_hospital(
    hospital_id: int,
    payload: V1HospitalUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Update hospital profile, facilities, or active state (Administrator only)."""
    try:
        hosp = HospitalService.update_hospital(db, hospital_id=hospital_id, payload=payload, actor=_auth)
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.patch("/{hospital_id}/approval", response_model=V1HospitalResponse)
def approve_or_reject_v1_hospital(
    hospital_id: int,
    payload: V1HospitalApprovalRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Approve or reject a hospital for emergency routing eligibility (Administrator only)."""
    try:
        hosp = HospitalService.set_approval_status(db, hospital_id=hospital_id, payload=payload, actor=_auth)
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.post("/{hospital_id}/assign-staff", response_model=V1HospitalResponse)
def assign_staff_to_v1_hospital(
    hospital_id: int,
    payload: V1HospitalAssignStaffRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Bind or unbind a Hospital Staff user account to a hospital (Administrator only)."""
    try:
        hosp = HospitalService.assign_staff(
            db,
            hospital_id=hospital_id,
            user_id=payload.user_id,
            reassign=payload.reassign,
            actor=_auth,
        )
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.patch("/{hospital_id}/capacity", response_model=V1HospitalResponse)
def update_v1_hospital_capacity(
    hospital_id: int,
    payload: V1HospitalCapacityUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """Report validated general, ICU, and trauma bed availability for own hospital."""
    try:
        hosp = HospitalService.update_capacity(db, hospital_id=hospital_id, payload=payload, actor=_auth)
        return HospitalService.serialize_hospital(db, hosp)
    except Exception as exc:
        raise _handle_hospital_error(exc)


@router.get("/{hospital_id}/capacity-history", response_model=V1HospitalCapacityHistoryListResponse)
def get_v1_hospital_capacity_history(
    hospital_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """Retrieve timestamped capacity snapshots for own hospital."""
    try:
        items, total = HospitalService.get_capacity_history(
            db,
            hospital_id=hospital_id,
            actor=_auth,
            limit=limit,
            offset=offset,
        )
        return V1HospitalCapacityHistoryListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _handle_hospital_error(exc)
