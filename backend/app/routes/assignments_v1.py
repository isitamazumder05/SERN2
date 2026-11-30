from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.schemas.assignment import (
    V1AssignmentCreateRequest,
    V1AssignmentListResponse,
    V1AssignmentResponse,
)
from app.services.assignment_service import (
    AssignmentConflictError,
    AssignmentNotFoundError,
    AssignmentPermissionError,
    AssignmentService,
)

router = APIRouter(prefix="/assignments", tags=["Operational Assignments v1"])


def _handle_assignment_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AssignmentNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, AssignmentPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, AssignmentConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("", response_model=V1AssignmentResponse, status_code=status.HTTP_201_CREATED)
def create_v1_assignment(
    payload: V1AssignmentCreateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Explicitly assign an approved, available ambulance and optional hospital to a dispatch-approved emergency."""
    try:
        return AssignmentService.assign_unit(
            db,
            incident_id=payload.incident_id,
            emergency_id=payload.emergency_id,
            ambulance_id=payload.ambulance_id,
            hospital_id=payload.hospital_id,
            notes=payload.notes,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_assignment_error(exc)


@router.get("", response_model=V1AssignmentListResponse)
def list_v1_assignments(
    status_filter: Optional[str] = Query(None, alias="status"),
    ambulance_id: Optional[int] = Query(None),
    emergency_id: Optional[int] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """List operational assignments scoped by role and unit/hospital ownership."""
    try:
        items, total = AssignmentService.list_assignments(
            db,
            actor=_auth,
            status_filter=status_filter,
            ambulance_id=ambulance_id,
            emergency_id=emergency_id,
            limit=limit,
            offset=offset,
        )
        return V1AssignmentListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _handle_assignment_error(exc)
