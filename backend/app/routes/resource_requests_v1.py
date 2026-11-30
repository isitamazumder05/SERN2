from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.schemas.resource_request import (
    ResourceMoreInfoResponsePayload,
    ResourceRequestDetailResponse,
    ResourceRequestListResponse,
    ResourceRequestReviewPayload,
    StaffCandidateResponse,
)
from app.services.fleet_service import (
    FleetConflictError,
    FleetNotFoundError,
    FleetPermissionError,
)
from app.services.hospital_service import (
    HospitalConflictError,
    HospitalNotFoundError,
    HospitalPermissionError,
)
from app.services.resource_request_service import ResourceRequestService

router = APIRouter(prefix="/resource-requests", tags=["Resource Onboarding & Coordination v1"])


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, (FleetNotFoundError, HospitalNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (FleetPermissionError, HospitalPermissionError)):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, (FleetConflictError, HospitalConflictError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/staff-candidates", response_model=List[StaffCandidateResponse])
def list_staff_candidates(
    role: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """List Ambulance Staff and Hospital Staff accounts for Administrator association."""
    return ResourceRequestService.list_staff_candidates(db, role_filter=role)


@router.get("", response_model=ResourceRequestListResponse)
def list_resource_requests(
    resource_type: Optional[str] = Query(None),
    approval_status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """List ambulance and hospital onboarding requests scoped to caller role and ownership."""
    try:
        items, total = ResourceRequestService.list_requests(
            db,
            actor=_auth,
            resource_type=resource_type,
            approval_status=approval_status,
        )
        return ResourceRequestListResponse(items=items, total=total)
    except Exception as exc:
        raise _handle_err(exc)


@router.get("/{resource_type}/{resource_id}", response_model=ResourceRequestDetailResponse)
def get_resource_request_detail(
    resource_type: str,
    resource_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve complete details and coordination timeline for a resource request."""
    try:
        return ResourceRequestService.get_request_detail(
            db,
            resource_type=resource_type,
            resource_id=resource_id,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_err(exc)


@router.post("/{resource_type}/{resource_id}/review", response_model=ResourceRequestDetailResponse)
def review_resource_request(
    resource_type: str,
    resource_id: int,
    payload: ResourceRequestReviewPayload,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Administrator review action (PENDING_REVIEW, MORE_INFORMATION_REQUESTED, APPROVED, REJECTED, SUSPENDED)."""
    try:
        return ResourceRequestService.review_request(
            db,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=payload,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_err(exc)


@router.post("/{resource_type}/{resource_id}/respond-info", response_model=ResourceRequestDetailResponse)
def respond_resource_more_info(
    resource_type: str,
    resource_id: int,
    payload: ResourceMoreInfoResponsePayload,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Submit requested additional information for an onboarding request."""
    try:
        return ResourceRequestService.respond_more_info(
            db,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=payload,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_err(exc)
