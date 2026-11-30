from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.hospital import Hospital
from app.routes.auth import require_roles
from app.schemas.hospital import (
    HospitalCreate,
    HospitalResponse,
    HospitalUpdate,
)
from app.services.audit_service import AuditService

router = APIRouter(prefix="/hospitals", tags=["Hospitals"])


def _assert_hospital_access(auth: dict, hospital: Hospital) -> None:
    if auth.get("role") == "Administrator":
        return
    bound_id = auth.get("hospital_id")
    cred_id = (auth.get("credential_id") or "").strip()
    matches_id = bound_id is not None and bound_id == hospital.id
    matches_cred = bool(cred_id) and cred_id == hospital.hospital_code
    if not (matches_id or matches_cred):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You can only manage your assigned hospital.",
        )


@router.post("", response_model=HospitalResponse, status_code=status.HTTP_201_CREATED)
def register_hospital(
    payload: HospitalCreate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """Register hospital information."""
    is_admin = _auth.get("role") == "Administrator"
    user_id = None
    try:
        user_id = int(_auth.get("sub")) if _auth.get("sub") is not None else None
    except (TypeError, ValueError):
        user_id = None

    hospital = Hospital(
        name=payload.name,
        address=payload.address,
        latitude=payload.latitude,
        longitude=payload.longitude,
        contact_information=payload.contact_information,
        is_active=payload.is_active,
        approval_status="APPROVED" if is_admin else "PENDING",
        registered_by_user_id=user_id,
    )
    db.add(hospital)
    db.flush()
    if not hospital.hospital_code:
        hospital.hospital_code = f"HOSP-BLR-{hospital.id:02d}"
    AuditService.record(
        db,
        action="HOSPITAL_REGISTERED",
        entity_type="hospital",
        entity_id=hospital.id,
        actor=_auth,
        after_state={
            "name": hospital.name,
            "hospital_code": hospital.hospital_code,
            "approval_status": hospital.approval_status,
        },
        commit=False,
    )
    db.commit()
    db.refresh(hospital)
    return hospital


@router.get("", response_model=List[HospitalResponse])
def list_hospitals(
    active_only: bool = Query(True, description="Filter only active hospitals"),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """List hospitals (Administrator sees all; Hospital Staff fail-closed scoped to own bound hospital)."""
    query = db.query(Hospital)
    if active_only:
        query = query.filter(Hospital.is_active == True)
    if _auth.get("role") == "Hospital Staff":
        from sqlalchemy import or_

        bound_id = _auth.get("hospital_id")
        cred_id = (_auth.get("credential_id") or "").strip()
        conditions = []
        if bound_id is not None:
            conditions.append(Hospital.id == bound_id)
        if cred_id:
            conditions.append(Hospital.hospital_code == cred_id)
        if not conditions:
            return []
        query = query.filter(or_(*conditions))
    return query.order_by(Hospital.id.asc()).all()


@router.get("/{hospital_id}", response_model=HospitalResponse)
def get_hospital(
    hospital_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """Retrieve hospital details by ID (strictly hospital-scoped for Hospital Staff)."""
    hospital = db.query(Hospital).filter(Hospital.id == hospital_id).first()
    if not hospital:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hospital with ID {hospital_id} not found."
        )
    _assert_hospital_access(_auth, hospital)
    return hospital


@router.patch("/{hospital_id}", response_model=HospitalResponse)
def update_hospital(
    hospital_id: int,
    payload: HospitalUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Hospital Staff")),
):
    """Update hospital information."""
    hospital = db.query(Hospital).filter(Hospital.id == hospital_id).first()
    if not hospital:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hospital with ID {hospital_id} not found."
        )
    _assert_hospital_access(_auth, hospital)

    if payload.is_active is True and hospital.approval_status == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot activate a rejected hospital without administrator approval.",
        )

    before_state = {"name": hospital.name, "is_active": hospital.is_active}

    if payload.name is not None:
        hospital.name = payload.name
    if payload.address is not None:
        hospital.address = payload.address
    if payload.latitude is not None:
        hospital.latitude = payload.latitude
    if payload.longitude is not None:
        hospital.longitude = payload.longitude
    if payload.contact_information is not None:
        hospital.contact_information = payload.contact_information
    if payload.is_active is not None:
        hospital.is_active = payload.is_active

    AuditService.record(
        db,
        action="HOSPITAL_UPDATED",
        entity_type="hospital",
        entity_id=hospital.id,
        actor=_auth,
        before_state=before_state,
        after_state={"name": hospital.name, "is_active": hospital.is_active},
        commit=False,
    )
    db.commit()
    db.refresh(hospital)
    return hospital

