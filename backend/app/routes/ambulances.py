from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from app.database.connection import get_db
from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.schemas.ambulance import (
    AmbulanceCreate,
    AmbulanceUpdate,
    AmbulanceLocationUpdate,
    AmbulanceAvailabilityUpdate,
    AmbulanceTelemetry,
    AmbulanceResponse,
)
from app.utils.datetime_utils import utc_now
from app.services.websocket_manager import ws_manager
from app.services.audit_service import AuditService
from app.routes.auth import require_roles

router = APIRouter(prefix="/ambulances", tags=["Ambulances"])


def _resolve_staff_ambulance_ids(auth: dict) -> dict:
    try:
        uid = int(auth.get("sub")) if auth.get("sub") is not None else None
    except (TypeError, ValueError):
        uid = None
    return {
        "bound_id": auth.get("ambulance_id"),
        "uid": uid,
        "cred_id": (auth.get("credential_id") or "").strip(),
    }


def _assert_ambulance_access(auth: dict, ambulance: Ambulance) -> None:
    if auth.get("role") == "Administrator":
        return
    scope = _resolve_staff_ambulance_ids(auth)
    matches_id = scope["bound_id"] is not None and scope["bound_id"] == ambulance.id
    matches_uid = scope["uid"] is not None and ambulance.assigned_staff_user_id == scope["uid"]
    matches_cred = bool(scope["cred_id"]) and scope["cred_id"] in {
        ambulance.registration_number,
        ambulance.ambulance_code,
    }
    if not (matches_id or matches_uid or matches_cred):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You can only view or operate your assigned ambulance unit.",
        )


@router.post("", response_model=AmbulanceResponse, status_code=status.HTTP_201_CREATED)
def register_ambulance(
    payload: AmbulanceCreate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Register a new ambulance unit."""
    existing = db.query(Ambulance).filter(Ambulance.registration_number == payload.registration_number).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ambulance with registration '{payload.registration_number}' already exists."
        )

    ambulance = Ambulance(
        registration_number=payload.registration_number,
        latitude=payload.latitude,
        longitude=payload.longitude,
        status=payload.status or "AVAILABLE",
        approval_status="APPROVED",
    )
    db.add(ambulance)
    db.flush()
    if not ambulance.ambulance_code:
        ambulance.ambulance_code = f"AMB-{ambulance.id:03d}"
    AuditService.record(
        db,
        action="AMBULANCE_REGISTERED",
        entity_type="ambulance",
        entity_id=ambulance.id,
        actor=_auth,
        after_state={
            "registration_number": ambulance.registration_number,
            "status": ambulance.status,
            "approval_status": ambulance.approval_status,
        },
        commit=False,
    )
    db.commit()
    db.refresh(ambulance)
    return ambulance


@router.get("", response_model=List[AmbulanceResponse])
def list_ambulances(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by ambulance status"),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Retrieve ambulances (Administrator gets all; Ambulance Staff scoped strictly fail-closed to own unit)."""
    query = db.query(Ambulance)
    if status_filter:
        query = query.filter(Ambulance.status == status_filter.upper())
    if _auth.get("role") == "Ambulance Staff":
        from sqlalchemy import or_

        scope = _resolve_staff_ambulance_ids(db_auth=_auth) if False else _resolve_staff_ambulance_ids(_auth)
        conditions = []
        if scope["bound_id"] is not None:
            conditions.append(Ambulance.id == scope["bound_id"])
        if scope["uid"] is not None:
            conditions.append(Ambulance.assigned_staff_user_id == scope["uid"])
        if scope["cred_id"]:
            conditions.append(Ambulance.registration_number == scope["cred_id"])
            conditions.append(Ambulance.ambulance_code == scope["cred_id"])
        if not conditions:
            return []
        query = query.filter(or_(*conditions))
    return query.order_by(Ambulance.id.asc()).all()


@router.get("/{ambulance_id}", response_model=AmbulanceResponse)
def get_ambulance(
    ambulance_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Retrieve ambulance details by ID (strictly unit-scoped for Ambulance Staff)."""
    ambulance = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
    if not ambulance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ambulance with ID {ambulance_id} not found."
        )
    _assert_ambulance_access(_auth, ambulance)
    return ambulance


def _has_active_assignment(db: Session, ambulance_id: int) -> bool:
    """Check if ambulance is currently linked to an ongoing active assignment."""
    return (
        db.query(Assignment)
        .filter(Assignment.ambulance_id == ambulance_id, Assignment.status == "ACTIVE")
        .first()
        is not None
    )


@router.patch("/{ambulance_id}", response_model=AmbulanceResponse)
def update_ambulance(
    ambulance_id: int,
    payload: AmbulanceUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Update general ambulance attributes."""
    ambulance = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
    if not ambulance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ambulance with ID {ambulance_id} not found."
        )

    before_state = {
        "registration_number": ambulance.registration_number,
        "status": ambulance.status,
    }

    if payload.registration_number is not None and payload.registration_number != ambulance.registration_number:
        existing = db.query(Ambulance).filter(Ambulance.registration_number == payload.registration_number).first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ambulance with registration '{payload.registration_number}' already exists."
            )
        ambulance.registration_number = payload.registration_number

    if payload.latitude is not None:
        ambulance.latitude = payload.latitude
        ambulance.last_location_at = utc_now()
    if payload.longitude is not None:
        ambulance.longitude = payload.longitude
        ambulance.last_location_at = utc_now()
    if payload.status is not None and payload.status != ambulance.status:
        if _has_active_assignment(db, ambulance_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot change status for ambulance '{ambulance.registration_number}' while it has an active assignment."
            )
        ambulance.status = payload.status

    ambulance.last_updated = utc_now()
    AuditService.record(
        db,
        action="AMBULANCE_UPDATED",
        entity_type="ambulance",
        entity_id=ambulance.id,
        actor=_auth,
        before_state=before_state,
        after_state={"registration_number": ambulance.registration_number, "status": ambulance.status},
        commit=False,
    )
    db.commit()
    db.refresh(ambulance)
    return ambulance


@router.patch("/{ambulance_id}/location", response_model=AmbulanceResponse)
def update_ambulance_location(
    ambulance_id: int,
    payload: AmbulanceLocationUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Update geographic coordinates for an ambulance."""
    ambulance = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
    if not ambulance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ambulance with ID {ambulance_id} not found."
        )
    _assert_ambulance_access(_auth, ambulance)

    now = utc_now()
    ambulance.latitude = payload.latitude
    ambulance.longitude = payload.longitude
    ambulance.last_location_at = now
    ambulance.last_updated = now
    db.commit()
    db.refresh(ambulance)
    resp = AmbulanceResponse.model_validate(ambulance)
    ws_manager.broadcast_sync("AMBULANCE_LOCATION_UPDATED", resp.model_dump(), db=db)
    return resp


@router.patch("/{ambulance_id}/availability", response_model=AmbulanceResponse)
def update_ambulance_availability(
    ambulance_id: int,
    payload: AmbulanceAvailabilityUpdate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Set ambulance availability to AVAILABLE or UNAVAILABLE."""
    ambulance = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
    if not ambulance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ambulance with ID {ambulance_id} not found."
        )
    _assert_ambulance_access(_auth, ambulance)

    before_status = ambulance.status
    if payload.status != ambulance.status:
        if _has_active_assignment(db, ambulance_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot change availability for ambulance '{ambulance.registration_number}' while it has an active assignment."
            )
        if payload.status == "AVAILABLE":
            if not ambulance.is_active:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot mark an inactive ambulance as AVAILABLE.",
                )
            if ambulance.approval_status != "APPROVED":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot mark an ambulance with approval status '{ambulance.approval_status}' as AVAILABLE.",
                )
        ambulance.status = payload.status

    ambulance.last_updated = utc_now()
    AuditService.record(
        db,
        action="AMBULANCE_AVAILABILITY_UPDATED",
        entity_type="ambulance",
        entity_id=ambulance.id,
        actor=_auth,
        before_state={"status": before_status},
        after_state={"status": ambulance.status},
        commit=False,
    )
    db.commit()
    db.refresh(ambulance)
    return ambulance


@router.post("/{ambulance_id}/telemetry", response_model=AmbulanceResponse)
def stream_ambulance_telemetry(
    ambulance_id: int,
    payload: AmbulanceTelemetry,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """
    Ingest live GPS telemetry stream from the on-board ambulance unit.
    Validates unit authorization, active unit status, and enforces active mission
    ownership before allowing live transit stage updates.
    """
    ambulance = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
    if not ambulance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ambulance with ID {ambulance_id} not found."
        )
    _assert_ambulance_access(_auth, ambulance)

    if not ambulance.is_active or ambulance.approval_status == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Inactive or rejected ambulance units cannot stream operational telemetry.",
        )

    now = utc_now()
    ambulance.latitude = payload.latitude
    ambulance.longitude = payload.longitude
    ambulance.last_location_at = now
    if payload.status and payload.status != ambulance.status:
        has_active = _has_active_assignment(db, ambulance_id)
        allowed_telemetry_statuses = {"EN_ROUTE", "AT_SCENE", "TRANSPORTING", "AT_HOSPITAL"}
        if not has_active or payload.status not in allowed_telemetry_statuses:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Telemetry packets can only update active-mission transit stages (EN_ROUTE, AT_SCENE, TRANSPORTING, AT_HOSPITAL).",
            )
        # Ignore stale out-of-order EN_ROUTE packets if unit already reached scene or transporting
        if not (payload.status == "EN_ROUTE" and ambulance.status in {"AT_SCENE", "TRANSPORTING", "AT_HOSPITAL"}):
            ambulance.status = payload.status
    ambulance.last_updated = now
    db.commit()
    db.refresh(ambulance)

    telemetry_data = {
        "id": ambulance.id,
        "registration_number": ambulance.registration_number,
        "latitude": ambulance.latitude,
        "longitude": ambulance.longitude,
        "status": ambulance.status,
        "speed_kmh": payload.speed_kmh,
        "heading_deg": payload.heading_deg,
        "distance_remaining_km": payload.distance_remaining_km,
        "eta_seconds": payload.eta_seconds,
        "timestamp": ambulance.last_updated.isoformat()
    }

    # Broadcast scoped telemetry and location update
    ws_manager.broadcast_sync("AMBULANCE_TELEMETRY", telemetry_data, db=db)
    ws_manager.broadcast_sync("AMBULANCE_LOCATION_UPDATED", AmbulanceResponse.model_validate(ambulance).model_dump(), db=db)

    return ambulance

