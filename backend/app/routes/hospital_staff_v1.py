from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.schemas.hospital import V1HospitalResponse
from app.schemas.hospital_staff import (
    DirectHospitalStaffCreateRequest,
    DirectHospitalStaffCreateResponse,
    HospitalStaffDirectoryListResponse,
    HospitalStaffOverviewResponse,
    StaffAccountStatusRequest,
    StaffAccountStatusResponse,
    StaffActivationResultResponse,
    StaffInvitationActivateRequest,
    StaffInvitationCreateRequest,
    StaffInvitationResponse,
    StaffInvitationRevokeRequest,
    StaffInvitationValidationResponse,
    StaffPasswordResetRequest,
    StaffPasswordResetResponse,
)
from app.services.handover_service import _resolve_hospital_scope_id
from app.services.hospital_service import HospitalService
from app.services.rate_limiter import rate_limit_dependency
from app.services.staff_invitation_service import (
    InvitationConflictError,
    InvitationGoneError,
    InvitationNotFoundError,
    InvitationPermissionError,
    StaffInvitationService,
)

router = APIRouter(prefix="/hospital-staff", tags=["Hospital Staff Onboarding v1"])


def _handle_invite_err(exc: Exception) -> HTTPException:
    if isinstance(exc, InvitationNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, InvitationPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, InvitationGoneError):
        return HTTPException(status_code=status.HTTP_410_GONE, detail=str(exc))
    if isinstance(exc, InvitationConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/overview", response_model=HospitalStaffOverviewResponse)
def get_hospital_staff_overview(
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Administrator overview of approved hospitals, bound staff counts, and onboarding invitations."""
    return StaffInvitationService.get_overview(db)


@router.post("/accounts", response_model=DirectHospitalStaffCreateResponse, status_code=status.HTTP_201_CREATED)
def provision_hospital_staff_account(
    payload: DirectHospitalStaffCreateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="staff_invite_create",
            limit_attr="RATE_LIMIT_STAFF_INVITE_MAX",
            window_attr="RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Directly create and activate a Hospital Staff account bound to an approved active hospital
    (Administrator only; restricted to development/demo mode).
    """
    try:
        return StaffInvitationService.provision_direct_staff(
            db,
            hospital_id=payload.hospital_id,
            staff_name=payload.staff_name,
            staff_email=payload.staff_email,
            password=payload.password,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.get("/accounts", response_model=HospitalStaffDirectoryListResponse)
def list_hospital_staff_accounts(
    search: Optional[str] = Query(None),
    hospital_id: Optional[int] = Query(None, ge=1),
    is_active: Optional[bool] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """List all Hospital Staff accounts with optional search, hospital, and status filters (Administrator only)."""
    resolved_active = is_active
    if resolved_active is None and status:
        normalized = status.strip().lower()
        if normalized == "active":
            resolved_active = True
        elif normalized in ("deactivated", "inactive"):
            resolved_active = False
    return StaffInvitationService.list_hospital_staff_accounts(
        db,
        search=search,
        hospital_id=hospital_id,
        is_active=resolved_active,
    )


@router.post("/accounts/{user_id}/reset-password", response_model=StaffPasswordResetResponse)
def reset_hospital_staff_password(
    user_id: int,
    payload: StaffPasswordResetRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="staff_password_reset",
            limit_attr="RATE_LIMIT_STAFF_INVITE_MAX",
            window_attr="RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """Reset a Hospital Staff account password (Argon2id) and revoke active sessions (Administrator only)."""
    try:
        return StaffInvitationService.reset_hospital_staff_password(
            db,
            user_id=user_id,
            new_password=payload.new_password,
            generate_temporary=payload.generate_temporary,
            reason=payload.reason,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.patch("/accounts/{user_id}/status", response_model=StaffAccountStatusResponse)
def update_hospital_staff_account_status(
    user_id: int,
    payload: StaffAccountStatusRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Deactivate or reactivate a Hospital Staff account preserving DB record and hospital binding."""
    try:
        return StaffInvitationService.set_hospital_staff_status(
            db,
            user_id=user_id,
            is_active=payload.is_active,
            reason=payload.reason,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.post("/invitations", response_model=StaffInvitationResponse, status_code=status.HTTP_201_CREATED)
def create_hospital_staff_invitation(
    payload: StaffInvitationCreateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="staff_invite_create",
            limit_attr="RATE_LIMIT_STAFF_INVITE_MAX",
            window_attr="RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """Create a single-use onboarding invitation for an approved active hospital (Administrator only)."""
    try:
        return StaffInvitationService.create_invitation(
            db,
            hospital_id=payload.hospital_id,
            staff_name=payload.staff_name,
            staff_email=payload.staff_email,
            expires_in_hours=payload.expires_in_hours,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.get("/invitations", response_model=List[StaffInvitationResponse])
def list_hospital_staff_invitations(
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """List hospital staff invitations (Administrator only; raw tokens never returned)."""
    return StaffInvitationService.list_invitations(db)


@router.get("/invitations/{invitation_id}", response_model=StaffInvitationResponse)
def get_hospital_staff_invitation(
    invitation_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Inspect a single hospital staff invitation status (Administrator only)."""
    try:
        return StaffInvitationService.get_invitation(db, invitation_id)
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.post("/invitations/{invitation_id}/revoke", response_model=StaffInvitationResponse)
def revoke_hospital_staff_invitation(
    invitation_id: int,
    payload: StaffInvitationRevokeRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Revoke an unused hospital staff invitation (Administrator only)."""
    try:
        return StaffInvitationService.revoke_invitation(
            db,
            invitation_id=invitation_id,
            reason=payload.reason,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.post("/invitations/{invitation_id}/reissue", response_model=StaffInvitationResponse)
def reissue_hospital_staff_invitation(
    invitation_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="staff_invite_reissue",
            limit_attr="RATE_LIMIT_STAFF_INVITE_MAX",
            window_attr="RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """Reissue an expired, revoked, or unused pending invitation (Administrator only)."""
    try:
        return StaffInvitationService.reissue_invitation(
            db,
            invitation_id=invitation_id,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.get("/activate/validate", response_model=StaffInvitationValidationResponse)
def validate_staff_activation_token(
    token: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="staff_invite_validate",
            limit_attr="RATE_LIMIT_STAFF_INVITE_MAX",
            window_attr="RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS",
            key_by="ip",
        )
    ),
):
    """Validate a single-use hospital staff activation token without consuming it."""
    try:
        return StaffInvitationService.validate_token(db, token)
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.post("/activate", response_model=StaffActivationResultResponse)
def activate_hospital_staff_account(
    payload: StaffInvitationActivateRequest,
    db: Session = Depends(get_db),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="staff_invite_activate",
            limit_attr="RATE_LIMIT_STAFF_INVITE_MAX",
            window_attr="RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS",
            key_by="ip",
        )
    ),
):
    """Activate an invited Hospital Staff account with an Argon2id password and server-derived hospital binding."""
    try:
        return StaffInvitationService.activate_invitation(
            db,
            raw_token=payload.token,
            password=payload.password,
        )
    except Exception as exc:
        raise _handle_invite_err(exc)


@router.get("/my-hospital", response_model=V1HospitalResponse)
def get_my_assigned_hospital(
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Hospital Staff")),
):
    """Retrieve the authenticated Hospital Staff member's assigned hospital."""
    hosp_id = _resolve_hospital_scope_id(db, _auth)
    if hosp_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No hospital is currently bound to this Hospital Staff account.",
        )
    hosp = HospitalService.get_hospital_by_id(db, hosp_id)
    HospitalService.assert_hospital_access(hosp, _auth)
    return HospitalService.serialize_hospital(db, hosp)
