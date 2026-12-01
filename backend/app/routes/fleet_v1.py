from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.schemas.ambulance import (
    V1AmbulanceApprovalRequest,
    V1AmbulanceAssignStaffRequest,
    V1AmbulanceCreate,
    V1AmbulanceFleetListResponse,
    V1AmbulanceListResponse,
    V1AmbulanceLocationUpdate,
    V1AmbulanceOnboardingRequest,
    V1AmbulanceResponse,
    V1AmbulanceStatusUpdate,
    V1AmbulanceUpdate,
)
from app.schemas.fleet_staff import (
    AmbulanceStaffCreateRequest,
    AmbulanceStaffDirectoryResponse,
    AmbulanceStaffMemberResponse,
)
from app.schemas.hospital_staff import (
    StaffAccountStatusRequest,
    StaffAccountStatusResponse,
    StaffPasswordResetRequest,
    StaffPasswordResetResponse,
)
from app.services.fleet_service import (
    FleetConflictError,
    FleetNotFoundError,
    FleetPermissionError,
    FleetService,
)

router = APIRouter(prefix="/ambulances", tags=["Fleet Management v1"])


def _handle_fleet_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FleetNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, FleetPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, FleetConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("", response_model=V1AmbulanceListResponse)
def list_v1_ambulances(
    status_filter: Optional[str] = Query(None, alias="status"),
    approval_status: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    vehicle_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """List ambulance fleet (Administrators see all; Ambulance Staff sees only their assigned unit)."""
    try:
        rows, total = FleetService.list_ambulances(
            db,
            actor=_auth,
            status_filter=status_filter,
            approval_status=approval_status,
            is_active=is_active,
            vehicle_type=vehicle_type,
            search=search,
            limit=limit,
            offset=offset,
        )
        return V1AmbulanceListResponse(
            items=[FleetService.serialize_ambulance(db, row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.post("/requests", response_model=V1AmbulanceResponse, status_code=status.HTTP_201_CREATED)
def submit_v1_ambulance_onboarding_request(
    payload: V1AmbulanceOnboardingRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Ambulance Staff", "Administrator")),
):
    """Submit a new ambulance registration request (starts SUBMITTED & inactive until Administrator approval)."""
    try:
        amb = FleetService.submit_onboarding_request(db, payload=payload, actor=_auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.post("", response_model=V1AmbulanceResponse, status_code=status.HTTP_201_CREATED)
def create_v1_ambulance(
    payload: V1AmbulanceCreate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Register a new ambulance unit in the fleet (Administrator only)."""
    try:
        amb = FleetService.register_ambulance(db, payload=payload, actor=_auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.get("/fleet", response_model=V1AmbulanceFleetListResponse)
def list_approved_v1_fleet(
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Read-only directory of administrator-approved ambulances (omits private staff info)."""
    items = FleetService.list_approved_fleet(db, actor=_auth)
    return V1AmbulanceFleetListResponse(items=items, total=len(items))


@router.get("/staff/accounts", response_model=AmbulanceStaffDirectoryResponse)
def list_ambulance_staff_accounts(
    search: Optional[str] = Query(None),
    ambulance_id: Optional[int] = Query(None, ge=1),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """List Ambulance Staff accounts (Administrator only; never exposes password hashes)."""
    resolved_active = None
    if status_filter:
        norm = status_filter.strip().lower()
        if norm == "active":
            resolved_active = True
        elif norm in ("deactivated", "inactive"):
            resolved_active = False
    return FleetService.list_ambulance_staff_accounts(
        db,
        search=search,
        ambulance_id=ambulance_id,
        is_active=resolved_active,
    )


@router.post("/staff/accounts", response_model=AmbulanceStaffMemberResponse, status_code=status.HTTP_201_CREATED)
def provision_ambulance_staff_account(
    payload: AmbulanceStaffCreateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Provision an active Argon2id Ambulance Staff account bound to an approved ambulance (Administrator only)."""
    try:
        return FleetService.provision_ambulance_staff(
            db,
            ambulance_id=payload.ambulance_id,
            staff_name=payload.staff_name,
            staff_email=payload.staff_email,
            password=payload.password,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.post("/staff/accounts/{user_id}/reset-password", response_model=StaffPasswordResetResponse)
def reset_ambulance_staff_password(
    user_id: int,
    payload: StaffPasswordResetRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Reset an Ambulance Staff account password (Argon2id) and revoke active sessions (Administrator only)."""
    try:
        return FleetService.reset_ambulance_staff_password(
            db,
            user_id=user_id,
            new_password=payload.new_password,
            generate_temporary=payload.generate_temporary,
            reason=payload.reason,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.patch("/staff/accounts/{user_id}/status", response_model=StaffAccountStatusResponse)
def update_ambulance_staff_status(
    user_id: int,
    payload: StaffAccountStatusRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Deactivate or reactivate an Ambulance Staff account while preserving unit binding (Administrator only)."""
    try:
        return FleetService.set_ambulance_staff_status(
            db,
            user_id=user_id,
            is_active=payload.is_active,
            reason=payload.reason,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.get("/{ambulance_id}", response_model=V1AmbulanceResponse)
def get_v1_ambulance(
    ambulance_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Retrieve a single ambulance unit subject to ownership controls."""
    try:
        amb = FleetService.get_ambulance_by_id(db, ambulance_id)
        FleetService.assert_ambulance_access(amb, _auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.patch("/{ambulance_id}", response_model=V1AmbulanceResponse)
def update_v1_ambulance(
    ambulance_id: int,
    payload: V1AmbulanceUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Update ambulance metadata or deactivate/reactivate unit (Administrator only)."""
    try:
        amb = FleetService.update_ambulance(db, ambulance_id=ambulance_id, payload=payload, actor=_auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.patch("/{ambulance_id}/approval", response_model=V1AmbulanceResponse)
def approve_or_reject_v1_ambulance(
    ambulance_id: int,
    payload: V1AmbulanceApprovalRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Approve or reject an ambulance unit for operational dispatch (Administrator only)."""
    try:
        amb = FleetService.set_approval_status(db, ambulance_id=ambulance_id, payload=payload, actor=_auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.post("/{ambulance_id}/assign-staff", response_model=V1AmbulanceResponse)
def assign_staff_to_v1_ambulance(
    ambulance_id: int,
    payload: V1AmbulanceAssignStaffRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Bind or unbind an Ambulance Staff user account to an ambulance unit (Administrator only)."""
    try:
        amb = FleetService.assign_staff(
            db,
            ambulance_id=ambulance_id,
            user_id=payload.user_id,
            reassign=payload.reassign,
            actor=_auth,
        )
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.patch("/{ambulance_id}/status", response_model=V1AmbulanceResponse)
def update_v1_ambulance_status(
    ambulance_id: int,
    payload: V1AmbulanceStatusUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Transition ambulance operational status enforcing state machine rules and unit ownership."""
    try:
        amb = FleetService.update_status(db, ambulance_id=ambulance_id, payload=payload, actor=_auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)


@router.patch("/{ambulance_id}/location", response_model=V1AmbulanceResponse)
def update_v1_ambulance_location(
    ambulance_id: int,
    payload: V1AmbulanceLocationUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Report timestamped GPS coordinates for an ambulance unit (never alters operational state)."""
    try:
        amb = FleetService.update_location(db, ambulance_id=ambulance_id, payload=payload, actor=_auth)
        return FleetService.serialize_ambulance(db, amb)
    except Exception as exc:
        raise _handle_fleet_error(exc)
