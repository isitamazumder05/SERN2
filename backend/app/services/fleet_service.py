from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent
from app.models.resource_request_event import ResourceRequestEvent
from app.models.user import User
from app.schemas.ambulance import (
    AMBULANCE_STATUS_LABELS,
    V1ActiveAssignmentSummary,
    V1AmbulanceApprovalRequest,
    V1AmbulanceCreate,
    V1AmbulanceFleetItem,
    V1AmbulanceLocationUpdate,
    V1AmbulanceOnboardingRequest,
    V1AmbulanceResponse,
    V1AmbulanceStatusUpdate,
    V1AmbulanceUpdate,
    V1AssignedStaffSummary,
)
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.services.websocket_manager import ws_manager
from app.utils.datetime_utils import utc_now

ACTIVE_MISSION_TRANSITIONS = {
    "ASSIGNED": {"EN_ROUTE"},
    "EN_ROUTE": {"AT_SCENE"},
    "AT_SCENE": {"TRANSPORTING"},
    "TRANSPORTING": {"AT_HOSPITAL"},
    "AT_HOSPITAL": set(),
}

EMERGENCY_MISSION_STATUS_MAP = {
    "EN_ROUTE": "EN_ROUTE",
    "AT_SCENE": "AT_SCENE",
    "TRANSPORTING": "TRANSPORTING",
}


class FleetNotFoundError(ValueError):
    pass


class FleetPermissionError(PermissionError):
    pass


class FleetConflictError(ValueError):
    pass


def _parse_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _location_freshness(last_location_at) -> Tuple[str, bool, Optional[int]]:
    if last_location_at is None:
        return "UNREPORTED", True, None
    age = utc_now() - last_location_at
    age_seconds = max(0, int(age.total_seconds()))
    if age > timedelta(minutes=settings.LOCATION_STALE_MINUTES):
        return "STALE", True, age_seconds
    return "CURRENT", False, age_seconds


def _snapshot(amb: Ambulance) -> Dict[str, Any]:
    return {
        "registration_number": amb.registration_number,
        "ambulance_code": amb.ambulance_code,
        "vehicle_type": amb.vehicle_type,
        "status": amb.status,
        "is_active": amb.is_active,
        "approval_status": amb.approval_status,
        "assigned_staff_user_id": amb.assigned_staff_user_id,
    }


class FleetService:
    """Service managing Ambulance Fleet CRUD, approval, staff binding, status transitions, and location tracking."""

    @staticmethod
    def serialize_ambulance(db: Session, amb: Ambulance) -> V1AmbulanceResponse:
        freshness, is_stale, age_seconds = _location_freshness(amb.last_location_at)

        staff_summary = None
        if amb.assigned_staff_user_id is not None:
            staff_user = db.query(User).filter(User.id == amb.assigned_staff_user_id).first()
            if staff_user:
                staff_summary = V1AssignedStaffSummary(
                    id=staff_user.id,
                    name=staff_user.name,
                    email=staff_user.email,
                    credential_id=staff_user.credential_id,
                )

        active_summary = None
        active_assign = (
            db.query(Assignment)
            .filter(Assignment.ambulance_id == amb.id, Assignment.status == "ACTIVE")
            .order_by(Assignment.id.desc())
            .first()
        )
        if active_assign:
            em = db.query(Emergency).filter(Emergency.id == active_assign.emergency_id).first()
            inc = db.query(Incident).filter(Incident.emergency_id == active_assign.emergency_id).first() if em else None
            active_summary = V1ActiveAssignmentSummary(
                assignment_id=active_assign.id,
                emergency_id=active_assign.emergency_id,
                incident_id=inc.id if inc else None,
                incident_reference_code=inc.reference_code if inc else None,
                hospital_id=em.hospital_id if em else None,
                emergency_status=em.status if em else "UNKNOWN",
                assignment_timestamp=active_assign.assignment_timestamp,
            )

        return V1AmbulanceResponse(
            id=amb.id,
            registration_number=amb.registration_number,
            ambulance_code=amb.ambulance_code,
            vehicle_type=amb.vehicle_type,
            status=amb.status,
            status_label=AMBULANCE_STATUS_LABELS.get(amb.status, amb.status),
            is_active=amb.is_active,
            approval_status=amb.approval_status,
            approval_notes=amb.approval_notes,
            base_location=amb.base_location,
            contact_details=amb.contact_details,
            supporting_info=amb.supporting_info,
            registered_by_user_id=amb.registered_by_user_id,
            assigned_staff_user_id=amb.assigned_staff_user_id,
            assigned_staff=staff_summary,
            latitude=amb.latitude,
            longitude=amb.longitude,
            last_location_at=amb.last_location_at,
            location_freshness=freshness,
            is_location_stale=is_stale,
            location_age_seconds=age_seconds,
            active_assignment=active_summary,
            last_updated=amb.last_updated,
            created_at=amb.created_at,
        )

    @staticmethod
    def assert_ambulance_access(amb: Ambulance, actor: dict) -> None:
        role = actor.get("role")
        if role == "Administrator":
            return
        if role == "Ambulance Staff":
            uid = _parse_int(actor.get("sub"))
            bound_id = _parse_int(actor.get("ambulance_id"))
            cred_id = (actor.get("credential_id") or "").strip()
            matches_id = bound_id is not None and bound_id == amb.id
            matches_staff_fk = uid is not None and amb.assigned_staff_user_id == uid
            matches_reg = uid is not None and amb.registered_by_user_id == uid
            matches_cred = bool(cred_id) and cred_id in {amb.registration_number, amb.ambulance_code}
            if matches_id or matches_staff_fk or matches_reg or matches_cred:
                return
            raise FleetPermissionError("Access denied: You can only view or operate your assigned ambulance unit.")
        raise FleetPermissionError("Access denied: Role is not authorized to access ambulance fleet records.")

    @classmethod
    def get_ambulance_by_id(cls, db: Session, ambulance_id: int) -> Ambulance:
        amb = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
        if not amb:
            raise FleetNotFoundError(f"Ambulance #{ambulance_id} not found.")
        return amb

    @classmethod
    def list_ambulances(
        cls,
        db: Session,
        *,
        actor: dict,
        status_filter: Optional[str] = None,
        approval_status: Optional[str] = None,
        is_active: Optional[bool] = None,
        vehicle_type: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Ambulance], int]:
        role = actor.get("role")
        query = db.query(Ambulance)

        if role == "Ambulance Staff":
            uid = _parse_int(actor.get("sub"))
            bound_id = _parse_int(actor.get("ambulance_id"))
            cred_id = (actor.get("credential_id") or "").strip()
            filters = []
            if bound_id is not None:
                filters.append(Ambulance.id == bound_id)
            if uid is not None:
                filters.append(Ambulance.assigned_staff_user_id == uid)
                filters.append(Ambulance.registered_by_user_id == uid)
            if cred_id:
                filters.append(Ambulance.registration_number == cred_id)
                filters.append(Ambulance.ambulance_code == cred_id)
            if not filters:
                return [], 0
            from sqlalchemy import or_
            query = query.filter(or_(*filters))
        elif role != "Administrator":
            raise FleetPermissionError("Access denied: Role is not authorized to list ambulance units.")

        if status_filter:
            query = query.filter(Ambulance.status == status_filter.strip().upper().replace("-", "_").replace(" ", "_"))
        if approval_status:
            query = query.filter(Ambulance.approval_status == approval_status.strip().upper())
        if is_active is not None:
            query = query.filter(Ambulance.is_active == is_active)
        if vehicle_type:
            query = query.filter(Ambulance.vehicle_type == vehicle_type.strip().upper())
        if search:
            term = f"%{search.strip()}%"
            query = query.filter(
                (Ambulance.registration_number.ilike(term))
                | (Ambulance.ambulance_code.ilike(term))
            )

        total = query.count()
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        rows = query.order_by(Ambulance.id.asc()).offset(safe_offset).limit(safe_limit).all()
        return rows, total

    @classmethod
    def list_approved_fleet(cls, db: Session, *, actor: dict) -> List[V1AmbulanceFleetItem]:
        """Sanitized read-only directory of administrator-approved active ambulances."""
        uid = _parse_int(actor.get("sub"))
        bound_id = _parse_int(actor.get("ambulance_id"))
        cred_id = (actor.get("credential_id") or "").strip()
        rows = (
            db.query(Ambulance)
            .filter(Ambulance.approval_status == "APPROVED", Ambulance.is_active.is_(True))
            .order_by(Ambulance.id.asc())
            .all()
        )
        items: List[V1AmbulanceFleetItem] = []
        for amb in rows:
            freshness, is_stale, age_seconds = _location_freshness(amb.last_location_at)
            is_own = (
                (bound_id is not None and bound_id == amb.id)
                or (uid is not None and amb.assigned_staff_user_id == uid)
                or (bool(cred_id) and cred_id in {amb.registration_number, amb.ambulance_code})
            )
            items.append(
                V1AmbulanceFleetItem(
                    id=amb.id,
                    ambulance_code=amb.ambulance_code,
                    registration_number=amb.registration_number,
                    vehicle_type=amb.vehicle_type,
                    base_location=amb.base_location,
                    approval_status=amb.approval_status,
                    status=amb.status,
                    status_label=AMBULANCE_STATUS_LABELS.get(amb.status, amb.status),
                    is_active=amb.is_active,
                    is_own_unit=is_own,
                    last_location_at=amb.last_location_at,
                    location_freshness=freshness,
                    is_location_stale=is_stale,
                    location_age_seconds=age_seconds,
                    last_updated=amb.last_updated,
                )
            )
        return items

    @classmethod
    def register_ambulance(
        cls,
        db: Session,
        *,
        payload: V1AmbulanceCreate,
        actor: dict,
    ) -> Ambulance:
        if db.query(Ambulance).filter(Ambulance.registration_number == payload.registration_number).first():
            raise FleetConflictError(f"Ambulance registration '{payload.registration_number}' already exists.")
        if db.query(Ambulance).filter(Ambulance.ambulance_code == payload.ambulance_code).first():
            raise FleetConflictError(f"Ambulance code '{payload.ambulance_code}' already exists.")

        staff_user = None
        if payload.assigned_staff_user_id is not None:
            staff_user = cls._validate_staff_candidate(db, payload.assigned_staff_user_id, target_amb_id=None)

        amb = Ambulance(
            registration_number=payload.registration_number,
            ambulance_code=payload.ambulance_code,
            vehicle_type=payload.vehicle_type,
            base_location=payload.base_location.strip() if payload.base_location else None,
            contact_details=payload.contact_details.strip() if payload.contact_details else None,
            supporting_info=payload.supporting_info.strip() if payload.supporting_info else None,
            latitude=payload.latitude,
            longitude=payload.longitude,
            status="OUT_OF_SERVICE" if not payload.is_active else payload.status,
            is_active=payload.is_active,
            approval_status="APPROVED",
            registered_by_user_id=_parse_int(actor.get("sub")),
            assigned_staff_user_id=staff_user.id if staff_user else None,
            last_location_at=None,  # Explicit: location must come from a real location/telemetry update
        )
        db.add(amb)
        db.flush()

        if staff_user:
            cls._bind_user_to_ambulance(db, user=staff_user, ambulance=amb)

        AuditService.record(
            db,
            action="AMBULANCE_REGISTERED",
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            after_state=_snapshot(amb),
            commit=False,
        )
        db.commit()
        db.refresh(amb)
        return amb

    @classmethod
    def submit_onboarding_request(
        cls,
        db: Session,
        *,
        payload: V1AmbulanceOnboardingRequest,
        actor: dict,
    ) -> Ambulance:
        if actor.get("role") not in {"Ambulance Staff", "Administrator"}:
            raise FleetPermissionError("Only Ambulance Staff or Administrators can submit ambulance onboarding requests.")

        if db.query(Ambulance).filter(Ambulance.registration_number == payload.registration_number).first():
            raise FleetConflictError(f"Ambulance registration '{payload.registration_number}' already exists.")
        if db.query(Ambulance).filter(Ambulance.ambulance_code == payload.ambulance_code).first():
            raise FleetConflictError(f"Ambulance code '{payload.ambulance_code}' already exists.")

        uid = _parse_int(actor.get("sub"))
        staff_user = db.query(User).filter(User.id == uid).first() if uid is not None else None
        bind_staff_id = None
        if staff_user and staff_user.role == "Ambulance Staff" and staff_user.ambulance_id is None:
            bind_staff_id = staff_user.id

        amb = Ambulance(
            registration_number=payload.registration_number,
            ambulance_code=payload.ambulance_code,
            vehicle_type=payload.vehicle_type,
            base_location=payload.base_location,
            contact_details=payload.contact_details,
            supporting_info=payload.supporting_info.strip() if payload.supporting_info else None,
            latitude=payload.latitude,
            longitude=payload.longitude,
            status="OUT_OF_SERVICE",
            is_active=False,
            approval_status="SUBMITTED",
            approval_notes="Registration request submitted for Administrator review.",
            registered_by_user_id=uid,
            assigned_staff_user_id=bind_staff_id,
            last_location_at=None,
        )
        db.add(amb)
        db.flush()

        if bind_staff_id and staff_user:
            staff_user.ambulance_id = amb.id

        db.add(
            ResourceRequestEvent(
                resource_type="AMBULANCE",
                resource_id=amb.id,
                actor_user_id=uid,
                actor_role=actor.get("role") or "Ambulance Staff",
                from_status=None,
                to_status="SUBMITTED",
                note=f"Ambulance onboarding submitted ({amb.ambulance_code} / {amb.registration_number}).",
            )
        )
        AuditService.record(
            db,
            action="AMBULANCE_ONBOARDING_SUBMITTED",
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            after_state=_snapshot(amb),
            commit=False,
        )
        NotificationService.record_notification(
            db=db,
            recipient="Administrator",
            notification_type="RESOURCE_ONBOARDING_SUBMITTED",
            message=f"New Ambulance registration request {amb.ambulance_code} ({amb.registration_number}) awaiting review.",
            allow_external=False,
        )
        db.commit()
        db.refresh(amb)
        serialized = cls.serialize_ambulance(db, amb)
        ws_manager.broadcast_sync("RESOURCE_REQUEST_UPDATED", serialized.model_dump(), db=db)
        return amb

    @classmethod
    def update_ambulance(
        cls,
        db: Session,
        *,
        ambulance_id: int,
        payload: V1AmbulanceUpdate,
        actor: dict,
    ) -> Ambulance:
        amb = cls.get_ambulance_by_id(db, ambulance_id)
        before = _snapshot(amb)

        if payload.registration_number is not None and payload.registration_number != amb.registration_number:
            dup = db.query(Ambulance).filter(Ambulance.registration_number == payload.registration_number).first()
            if dup:
                raise FleetConflictError(f"Registration '{payload.registration_number}' is already in use.")
            amb.registration_number = payload.registration_number

        if payload.ambulance_code is not None and payload.ambulance_code != amb.ambulance_code:
            dup_code = db.query(Ambulance).filter(Ambulance.ambulance_code == payload.ambulance_code).first()
            if dup_code:
                raise FleetConflictError(f"Ambulance code '{payload.ambulance_code}' is already in use.")
            amb.ambulance_code = payload.ambulance_code

        if payload.vehicle_type is not None:
            amb.vehicle_type = payload.vehicle_type
        if payload.base_location is not None:
            amb.base_location = payload.base_location.strip() or None
        if payload.contact_details is not None:
            amb.contact_details = payload.contact_details.strip() or None
        if payload.supporting_info is not None:
            amb.supporting_info = payload.supporting_info.strip() or None

        if payload.is_active is not None and payload.is_active != amb.is_active:
            if not payload.is_active:
                active_assign = (
                    db.query(Assignment)
                    .filter(Assignment.ambulance_id == amb.id, Assignment.status == "ACTIVE")
                    .first()
                )
                if active_assign:
                    raise FleetConflictError(
                        f"Cannot deactivate ambulance '{amb.ambulance_code}' while it has an active assignment."
                    )
                amb.is_active = False
                amb.status = "OUT_OF_SERVICE"
            else:
                amb.is_active = True

        amb.last_updated = utc_now()
        AuditService.record(
            db,
            action="AMBULANCE_UPDATED" if amb.is_active == before["is_active"] else ("AMBULANCE_REACTIVATED" if amb.is_active else "AMBULANCE_DEACTIVATED"),
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(amb),
            commit=False,
        )
        db.commit()
        db.refresh(amb)
        return amb

    @classmethod
    def set_approval_status(
        cls,
        db: Session,
        *,
        ambulance_id: int,
        payload: V1AmbulanceApprovalRequest,
        actor: dict,
    ) -> Ambulance:
        amb = cls.get_ambulance_by_id(db, ambulance_id)
        target_approval = payload.approval_status
        clean_note = (payload.notes or "").strip()

        if target_approval in {"REJECTED", "MORE_INFORMATION_REQUESTED", "SUSPENDED"} and len(clean_note) < 3:
            raise ValueError(f"{target_approval} requires an explicit reason or prompt in notes (min 3 chars).")

        if target_approval in {"REJECTED", "SUSPENDED"}:
            active_assign = (
                db.query(Assignment)
                .filter(Assignment.ambulance_id == amb.id, Assignment.status == "ACTIVE")
                .first()
            )
            if active_assign:
                raise FleetConflictError(f"Cannot set ambulance to {target_approval} while it has an active assignment.")

        before = _snapshot(amb)
        prev_approval = amb.approval_status
        amb.approval_status = target_approval
        amb.approval_notes = clean_note or None

        if target_approval == "APPROVED":
            # Approval enables operational eligibility, but operational availability (AVAILABLE) remains separate.
            amb.is_active = True
            if amb.status not in {"AVAILABLE", "ON_HOLD", "OUT_OF_SERVICE", "ASSIGNED", "EN_ROUTE", "AT_SCENE", "TRANSPORTING", "AT_HOSPITAL"}:
                amb.status = "OUT_OF_SERVICE"
        elif target_approval in {"REJECTED", "SUSPENDED"}:
            amb.is_active = False
            amb.status = "OUT_OF_SERVICE"
        else:
            amb.is_active = False
            amb.status = "OUT_OF_SERVICE"

        amb.last_updated = utc_now()
        uid = _parse_int(actor.get("sub"))
        db.add(
            ResourceRequestEvent(
                resource_type="AMBULANCE",
                resource_id=amb.id,
                actor_user_id=uid,
                actor_role=actor.get("role") or "Administrator",
                from_status=prev_approval,
                to_status=target_approval,
                note=clean_note or f"Ambulance approval status updated to {target_approval}.",
            )
        )

        AuditService.record(
            db,
            action=f"AMBULANCE_{target_approval}",
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(amb),
            reason=amb.approval_notes,
            commit=False,
        )

        recipient_user = None
        for candidate_uid in (amb.assigned_staff_user_id, amb.registered_by_user_id):
            if candidate_uid is not None:
                recipient_user = db.query(User).filter(User.id == candidate_uid).first()
                if recipient_user:
                    break
        if recipient_user:
            NotificationService.record_notification(
                db=db,
                recipient=recipient_user.email,
                notification_type=f"RESOURCE_{target_approval}",
                message=f"Ambulance {amb.ambulance_code or amb.registration_number} status updated to {target_approval}."
                + (f" Note: {clean_note}" if clean_note else ""),
                allow_external=False,
            )

        db.commit()
        db.refresh(amb)
        serialized = cls.serialize_ambulance(db, amb)
        ws_manager.broadcast_sync("RESOURCE_REQUEST_UPDATED", serialized.model_dump(), db=db)
        return amb

    @classmethod
    def assign_staff(
        cls,
        db: Session,
        *,
        ambulance_id: int,
        user_id: Optional[int],
        reassign: bool = False,
        actor: dict,
    ) -> Ambulance:
        amb = cls.get_ambulance_by_id(db, ambulance_id)
        if user_id is not None and amb.approval_status != "APPROVED":
            raise FleetConflictError(
                f"Ambulance '{amb.ambulance_code or amb.registration_number}' must be APPROVED before binding operational staff."
            )
        before = _snapshot(amb)
        reassigned = False
        displaced_user = None

        if user_id is None:
            if amb.assigned_staff_user_id is not None:
                old_user = db.query(User).filter(User.id == amb.assigned_staff_user_id).first()
                if old_user and old_user.ambulance_id == amb.id:
                    old_user.ambulance_id = None
                    displaced_user = old_user
                amb.assigned_staff_user_id = None
            reason = "Staff unassigned from ambulance unit."
            action = "AMBULANCE_STAFF_UNASSIGNED"
        else:
            staff_user = cls._validate_staff_candidate(
                db, user_id, target_amb_id=amb.id, allow_reassign=reassign
            )
            reassigned = staff_user.ambulance_id is not None and staff_user.ambulance_id != amb.id
            if amb.assigned_staff_user_id is not None and amb.assigned_staff_user_id != staff_user.id:
                old_user = db.query(User).filter(User.id == amb.assigned_staff_user_id).first()
                if old_user and old_user.ambulance_id == amb.id:
                    old_user.ambulance_id = None
                    displaced_user = old_user
            cls._bind_user_to_ambulance(db, user=staff_user, ambulance=amb)
            amb.assigned_staff_user_id = staff_user.id
            action = "AMBULANCE_STAFF_REASSIGNED" if reassigned else "AMBULANCE_STAFF_ASSIGNED"
            reason = (
                f"{'Reassigned' if reassigned else 'Assigned'} staff user #{staff_user.id} "
                f"({staff_user.email}) to {amb.ambulance_code or amb.registration_number}."
            )
            NotificationService.record_notification(
                db=db,
                recipient=staff_user.email,
                notification_type="RESOURCE_STAFF_BOUND",
                message=f"You have been assigned to Ambulance {amb.ambulance_code or amb.registration_number}.",
                allow_external=False,
            )

        if displaced_user is not None:
            NotificationService.record_notification(
                db=db,
                recipient=displaced_user.email,
                notification_type="RESOURCE_STAFF_UNBOUND",
                message=f"Your assignment to Ambulance {amb.ambulance_code or amb.registration_number} was updated by an Administrator.",
                allow_external=False,
            )

        amb.last_updated = utc_now()
        AuditService.record(
            db,
            action=action,
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(amb),
            reason=reason,
            commit=False,
        )
        db.commit()
        db.refresh(amb)
        return amb

    @classmethod
    def update_status(
        cls,
        db: Session,
        *,
        ambulance_id: int,
        payload: V1AmbulanceStatusUpdate,
        actor: dict,
    ) -> Ambulance:
        amb = cls.get_ambulance_by_id(db, ambulance_id)
        cls.assert_ambulance_access(amb, actor)

        target_status = payload.status
        active_assign = (
            db.query(Assignment)
            .filter(Assignment.ambulance_id == amb.id, Assignment.status == "ACTIVE")
            .first()
        )
        before = _snapshot(amb)
        role = actor.get("role")
        uid = _parse_int(actor.get("sub"))
        now = utc_now()

        if active_assign:
            if target_status in {"AVAILABLE", "ON_HOLD", "OUT_OF_SERVICE", "ASSIGNED"}:
                raise FleetConflictError(
                    f"Cannot set ambulance '{amb.ambulance_code}' to '{target_status}' while it has an active assignment."
                )
            allowed = ACTIVE_MISSION_TRANSITIONS.get(amb.status, set())
            if target_status not in allowed:
                raise FleetConflictError(
                    f"Invalid active-mission status transition from '{amb.status}' to '{target_status}'."
                )

            amb.status = target_status
            amb.last_updated = now

            emergency = db.query(Emergency).filter(Emergency.id == active_assign.emergency_id).first()
            incident = db.query(Incident).filter(Incident.emergency_id == active_assign.emergency_id).first()

            if emergency:
                if target_status in EMERGENCY_MISSION_STATUS_MAP:
                    emergency.status = EMERGENCY_MISSION_STATUS_MAP[target_status]
                emergency.updated_at = now

                if emergency.hospital_id:
                    hosp = db.query(Hospital).filter(Hospital.id == emergency.hospital_id).first()
                    if hosp and target_status in {"TRANSPORTING", "AT_HOSPITAL"}:
                        is_sim = bool(incident and incident.source in {"ACCIDENT_SIMULATOR", "SIMULATED"})
                        NotificationService.record_notification(
                            db=db,
                            recipient=hosp.name,
                            hospital_id=hosp.id,
                            emergency_id=emergency.id,
                            notification_type="HOSPITAL_ALERT",
                            message=(
                                f"Ambulance {amb.ambulance_code or amb.registration_number} status updated to {target_status} "
                                f"for Emergency #{emergency.id}."
                            ),
                            allow_external=not is_sim,
                        )

            if incident:
                old_inc_status = incident.status
                if incident.status == "AMBULANCE_ASSIGNED":
                    incident.status = "RESPONDING"
                incident.updated_at = now
                note = payload.notes or f"Ambulance transitioned to {target_status}."
                if target_status == "AT_HOSPITAL":
                    note = payload.notes or "Ambulance arrived at destination hospital (awaiting explicit handover confirmation)."
                db.add(
                    IncidentEvent(
                        incident_id=incident.id,
                        actor_user_id=uid,
                        actor_role=role,
                        from_status=old_inc_status,
                        to_status=incident.status,
                        note=note,
                    )
                )
        else:
            if role != "Administrator" and target_status == "OUT_OF_SERVICE":
                raise FleetPermissionError("Only administrators can place an ambulance Out of Service.")
            if target_status not in {"AVAILABLE", "ON_HOLD", "OUT_OF_SERVICE"}:
                raise FleetConflictError(
                    f"Cannot set status '{target_status}' without an active emergency assignment."
                )
            if target_status in {"AVAILABLE", "ON_HOLD"}:
                if not amb.is_active:
                    raise FleetConflictError("Cannot mark an inactive ambulance Available or On Hold.")
                if amb.approval_status != "APPROVED":
                    raise FleetConflictError(
                        f"Cannot mark an ambulance with approval status '{amb.approval_status}' as '{target_status}'."
                    )
            amb.status = target_status
            amb.last_updated = now

        AuditService.record(
            db,
            action="AMBULANCE_STATUS_UPDATED",
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(amb),
            reason=payload.notes,
            commit=False,
        )
        db.commit()
        db.refresh(amb)

        serialized = cls.serialize_ambulance(db, amb)
        ws_manager.broadcast_sync("AMBULANCE_STATUS_UPDATED", serialized.model_dump(), db=db)
        ws_manager.broadcast_sync(
            "FLEET_DIRECTORY_UPDATED",
            {
                "ambulance_id": amb.id,
                "ambulance_code": amb.ambulance_code,
                "status": amb.status,
                "location_freshness": serialized.location_freshness,
                "last_updated": amb.last_updated.isoformat() if amb.last_updated else None,
            },
            db=db,
        )
        return amb

    @classmethod
    def update_location(
        cls,
        db: Session,
        *,
        ambulance_id: int,
        payload: V1AmbulanceLocationUpdate,
        actor: dict,
    ) -> Ambulance:
        amb = cls.get_ambulance_by_id(db, ambulance_id)
        cls.assert_ambulance_access(amb, actor)

        if not amb.is_active:
            raise FleetConflictError("Cannot update location for an inactive ambulance unit.")

        before = {"latitude": amb.latitude, "longitude": amb.longitude, "last_location_at": amb.last_location_at}
        now = utc_now()
        amb.latitude = payload.latitude
        amb.longitude = payload.longitude
        amb.last_location_at = now
        amb.last_updated = now

        AuditService.record(
            db,
            action="AMBULANCE_LOCATION_UPDATED",
            entity_type="ambulance",
            entity_id=amb.id,
            actor=actor,
            before_state=before,
            after_state={"latitude": amb.latitude, "longitude": amb.longitude, "last_location_at": now.isoformat()},
            commit=False,
        )
        db.commit()
        db.refresh(amb)

        serialized = cls.serialize_ambulance(db, amb)
        ws_manager.broadcast_sync("AMBULANCE_LOCATION_UPDATED", serialized.model_dump(), db=db)
        ws_manager.broadcast_sync(
            "FLEET_DIRECTORY_UPDATED",
            {
                "ambulance_id": amb.id,
                "ambulance_code": amb.ambulance_code,
                "status": amb.status,
                "location_freshness": serialized.location_freshness,
                "last_location_at": amb.last_location_at.isoformat() if amb.last_location_at else None,
            },
            db=db,
        )
        return amb

    @staticmethod
    def _validate_staff_candidate(
        db: Session,
        user_id: int,
        target_amb_id: Optional[int],
        allow_reassign: bool = False,
    ) -> User:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise FleetNotFoundError(f"Staff user #{user_id} not found.")
        if user.role != "Ambulance Staff":
            raise ValueError(f"User #{user_id} does not hold role 'Ambulance Staff'.")
        if not user.is_active:
            raise FleetConflictError(f"Staff user #{user_id} is deactivated.")

        if user.ambulance_id is not None and (target_amb_id is None or user.ambulance_id != target_amb_id):
            if not allow_reassign:
                raise FleetConflictError(
                    f"Staff user #{user_id} is already bound to ambulance #{user.ambulance_id}. Enable reassign to transfer."
                )
            active_on_bound = (
                db.query(Assignment)
                .filter(Assignment.ambulance_id == user.ambulance_id, Assignment.status == "ACTIVE")
                .first()
            )
            if active_on_bound:
                raise FleetConflictError(
                    f"Staff user #{user_id} cannot be reassigned while ambulance #{user.ambulance_id} has an active mission."
                )

        other_ambs = db.query(Ambulance).filter(Ambulance.assigned_staff_user_id == user.id).all()
        for other in other_ambs:
            if target_amb_id is not None and other.id == target_amb_id:
                continue
            if not allow_reassign:
                raise FleetConflictError(
                    f"Staff user #{user_id} is already bound to unit '{other.ambulance_code}'. Enable reassign to transfer."
                )
            active_on_other = (
                db.query(Assignment)
                .filter(Assignment.ambulance_id == other.id, Assignment.status == "ACTIVE")
                .first()
            )
            if active_on_other:
                raise FleetConflictError(
                    f"Staff user #{user_id} is currently assigned to unit '{other.ambulance_code}' with an active mission."
                )
            other.assigned_staff_user_id = None
        return user

    @staticmethod
    def _bind_user_to_ambulance(db: Session, *, user: User, ambulance: Ambulance) -> None:
        user.ambulance_id = ambulance.id
        user.credential_id = ambulance.registration_number
        db.add(user)

    @staticmethod
    def list_ambulance_staff_accounts(
        db: Session,
        *,
        search: Optional[str] = None,
        ambulance_id: Optional[int] = None,
        is_active: Optional[bool] = None,
    ):
        from sqlalchemy import or_
        from app.schemas.fleet_staff import AmbulanceStaffDirectoryResponse, AmbulanceStaffMemberResponse

        query = db.query(User).filter(User.role == "Ambulance Staff")
        if ambulance_id is not None:
            query = query.filter(User.ambulance_id == ambulance_id)
        if is_active is not None:
            query = query.filter(User.is_active.is_(is_active))
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.filter(or_(User.name.ilike(term), User.email.ilike(term)))

        users = query.order_by(User.id.asc()).all()
        ambs = {a.id: a for a in db.query(Ambulance).all()}
        items = []
        for u in users:
            amb = ambs.get(u.ambulance_id) if u.ambulance_id is not None else None
            items.append(
                AmbulanceStaffMemberResponse(
                    id=u.id,
                    name=u.name,
                    email=u.email,
                    role=u.role,
                    ambulance_id=u.ambulance_id,
                    ambulance_code=amb.ambulance_code if amb else None,
                    registration_number=amb.registration_number if amb else u.credential_id,
                    credential_id=u.credential_id,
                    is_active=u.is_active,
                    created_at=u.created_at,
                    updated_at=u.updated_at,
                )
            )
        return AmbulanceStaffDirectoryResponse(items=items, total=len(items))

    @classmethod
    def provision_ambulance_staff(
        cls,
        db: Session,
        *,
        ambulance_id: int,
        staff_name: str,
        staff_email: str,
        password: str,
        actor: dict,
    ):
        from app.schemas.fleet_staff import AmbulanceStaffMemberResponse
        from app.utils.passwords import hash_password

        amb = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
        if not amb:
            raise FleetNotFoundError(f"Ambulance #{ambulance_id} not found.")
        if amb.approval_status != "APPROVED" or not amb.is_active:
            raise FleetConflictError(
                f"Ambulance '{amb.ambulance_code or amb.registration_number}' must be APPROVED and active before provisioning staff."
            )

        clean_email = staff_email.strip().lower()
        if db.query(User).filter(User.email == clean_email).first():
            raise FleetConflictError(f"An account with email '{clean_email}' already exists.")

        user = User(
            name=staff_name.strip(),
            email=clean_email,
            password_hash=hash_password(password),
            role="Ambulance Staff",
            credential_id=amb.registration_number,
            is_active=True,
            token_version=0,
            ambulance_id=amb.id,
            hospital_id=None,
        )
        db.add(user)
        db.flush()

        if amb.assigned_staff_user_id is None:
            amb.assigned_staff_user_id = user.id

        AuditService.record(
            db,
            action="AMBULANCE_STAFF_PROVISIONED",
            entity_type="user",
            entity_id=user.id,
            actor=actor,
            after_state={
                "email": user.email,
                "role": user.role,
                "ambulance_id": amb.id,
                "ambulance_code": amb.ambulance_code,
                "registration_number": amb.registration_number,
                "is_active": True,
            },
            commit=False,
        )
        db.commit()
        db.refresh(user)
        return AmbulanceStaffMemberResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            ambulance_id=amb.id,
            ambulance_code=amb.ambulance_code,
            registration_number=amb.registration_number,
            credential_id=user.credential_id,
            is_active=user.is_active,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )

    @staticmethod
    def reset_ambulance_staff_password(
        db: Session,
        *,
        user_id: int,
        new_password: Optional[str],
        generate_temporary: bool,
        reason: Optional[str],
        actor: dict,
    ):
        from app.schemas.hospital_staff import StaffPasswordResetResponse
        from app.utils.passwords import hash_password
        import secrets
        import string

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise FleetNotFoundError(f"User #{user_id} not found.")
        if user.role != "Ambulance Staff":
            raise FleetPermissionError("Password reset via fleet management is restricted to Ambulance Staff accounts.")

        if generate_temporary:
            alphabet = string.ascii_letters + string.digits + "!@#$%"
            chosen_password = (
                secrets.choice(string.ascii_uppercase)
                + secrets.choice(string.ascii_lowercase)
                + secrets.choice(string.digits)
                + secrets.choice("!@#$%")
                + "".join(secrets.choice(alphabet) for _ in range(10))
            )
            returned_temp = chosen_password
        else:
            if not new_password:
                raise ValueError("Provide new_password or set generate_temporary=True.")
            chosen_password = new_password
            returned_temp = None

        user.password_hash = hash_password(chosen_password)
        user.token_version = (user.token_version or 0) + 1
        user.updated_at = utc_now()

        AuditService.record(
            db,
            action="AMBULANCE_STAFF_PASSWORD_RESET",
            entity_type="user",
            entity_id=user.id,
            actor=actor,
            after_state={
                "email": user.email,
                "ambulance_id": user.ambulance_id,
                "mode": "generated_temporary" if generate_temporary else "manual",
                "sessions_revoked": True,
                "token_version": user.token_version,
                "reason": (reason or "").strip() or None,
            },
            commit=False,
        )
        db.commit()
        return StaffPasswordResetResponse(
            success=True,
            message=f"Password reset for {user.email}. Active sessions have been revoked.",
            user_id=user.id,
            email=user.email,
            sessions_revoked=True,
            temporary_password=returned_temp,
        )

    @staticmethod
    def set_ambulance_staff_status(
        db: Session,
        *,
        user_id: int,
        is_active: bool,
        reason: Optional[str],
        actor: dict,
    ):
        from app.schemas.hospital_staff import StaffAccountStatusResponse

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise FleetNotFoundError(f"User #{user_id} not found.")
        if user.role != "Ambulance Staff":
            raise FleetPermissionError("Account status changes via fleet management are restricted to Ambulance Staff accounts.")

        if is_active and user.ambulance_id is not None:
            amb = db.query(Ambulance).filter(Ambulance.id == user.ambulance_id).first()
            if not amb or amb.approval_status != "APPROVED" or not amb.is_active:
                raise FleetConflictError(
                    "Cannot reactivate staff account because its assigned ambulance is not approved and active."
                )

        prev_active = bool(user.is_active)
        user.is_active = bool(is_active)
        sessions_revoked = False
        if not is_active:
            user.token_version = (user.token_version or 0) + 1
            sessions_revoked = True
        user.updated_at = utc_now()

        AuditService.record(
            db,
            action="AMBULANCE_STAFF_REACTIVATED" if is_active else "AMBULANCE_STAFF_DEACTIVATED",
            entity_type="user",
            entity_id=user.id,
            actor=actor,
            before_state={"is_active": prev_active},
            after_state={
                "email": user.email,
                "is_active": user.is_active,
                "ambulance_id": user.ambulance_id,
                "sessions_revoked": sessions_revoked,
                "reason": (reason or "").strip() or None,
            },
            commit=False,
        )
        db.commit()
        return StaffAccountStatusResponse(
            success=True,
            message=f"Ambulance Staff account {user.email} {'reactivated' if is_active else 'deactivated'}.",
            user_id=user.id,
            email=user.email,
            is_active=user.is_active,
            hospital_id=None,
            sessions_revoked=sessions_revoked,
        )
