from datetime import timedelta
from typing import Any, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent
from app.models.user import User
from app.schemas.assignment import V1AssignmentResponse
from app.services.audit_service import AuditService
from app.services.incident_service import IncidentService
from app.services.notification_service import NotificationService
from app.services.websocket_manager import ws_manager
from app.utils.datetime_utils import utc_now


class AssignmentNotFoundError(ValueError):
    pass


class AssignmentConflictError(ValueError):
    pass


class AssignmentPermissionError(PermissionError):
    pass


def _parse_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _collect_warnings(amb: Ambulance, hosp: Optional[Hospital]) -> List[str]:
    warnings: List[str] = []
    now = utc_now()
    if amb.last_location_at is None:
        warnings.append(f"Ambulance {amb.ambulance_code or amb.registration_number} has no recent GPS location report.")
    elif now - amb.last_location_at > timedelta(minutes=settings.LOCATION_STALE_MINUTES):
        warnings.append(f"Ambulance {amb.ambulance_code or amb.registration_number} location is stale.")

    if hosp is not None:
        if hosp.capacity_updated_at is None:
            warnings.append(f"Hospital '{hosp.name}' capacity has not been reported.")
        elif now - hosp.capacity_updated_at > timedelta(minutes=settings.CAPACITY_STALE_MINUTES):
            warnings.append(f"Hospital '{hosp.name}' capacity report is stale.")
    return warnings


class AssignmentService:
    """Explicit, atomic, auditable service binding ambulances & hospitals to dispatch-approved emergencies."""

    @staticmethod
    def serialize_assignment(
        db: Session,
        assign: Assignment,
        warnings: Optional[List[str]] = None,
    ) -> V1AssignmentResponse:
        em = db.query(Emergency).filter(Emergency.id == assign.emergency_id).first()
        amb = db.query(Ambulance).filter(Ambulance.id == assign.ambulance_id).first()
        inc = db.query(Incident).filter(Incident.emergency_id == assign.emergency_id).first()
        hosp = db.query(Hospital).filter(Hospital.id == em.hospital_id).first() if (em and em.hospital_id) else None

        return V1AssignmentResponse(
            id=assign.id,
            emergency_id=assign.emergency_id,
            incident_id=inc.id if inc else None,
            incident_reference_code=inc.reference_code if inc else None,
            ambulance_id=assign.ambulance_id,
            ambulance_code=amb.ambulance_code if amb else None,
            ambulance_registration_number=amb.registration_number if amb else "",
            hospital_id=hosp.id if hosp else None,
            hospital_name=hosp.name if hosp else None,
            hospital_code=hosp.hospital_code if hosp else None,
            emergency_status=em.status if em else "UNKNOWN",
            incident_status=inc.status if inc else None,
            status=assign.status,
            assignment_timestamp=assign.assignment_timestamp,
            warnings=warnings or [],
        )

    @classmethod
    def assign_unit(
        cls,
        db: Session,
        *,
        incident_id: Optional[int] = None,
        emergency_id: Optional[int] = None,
        ambulance_id: int,
        hospital_id: Optional[int] = None,
        notes: Optional[str] = None,
        actor: dict,
    ) -> V1AssignmentResponse:
        # 1. Resolve incident and emergency
        incident: Optional[Incident] = None
        emergency: Optional[Emergency] = None

        if incident_id is not None:
            incident = db.query(Incident).filter(Incident.id == incident_id).first()
            if not incident:
                raise AssignmentNotFoundError(f"Incident #{incident_id} not found.")
            if incident.status != "DISPATCH_APPROVED":
                raise AssignmentConflictError(
                    f"Incident #{incident.id} must be in status 'DISPATCH_APPROVED' before ambulance assignment (current: '{incident.status}')."
                )
            if incident.emergency_id is None:
                raise AssignmentConflictError(f"Incident #{incident.id} has no dispatch-approved emergency record.")
            emergency = db.query(Emergency).filter(Emergency.id == incident.emergency_id).first()
            if not emergency:
                raise AssignmentNotFoundError(f"Linked emergency #{incident.emergency_id} not found.")
            if emergency_id is not None and emergency.id != emergency_id:
                raise AssignmentConflictError("incident_id does not match provided emergency_id.")
        elif emergency_id is not None:
            emergency = db.query(Emergency).filter(Emergency.id == emergency_id).first()
            if not emergency:
                raise AssignmentNotFoundError(f"Emergency #{emergency_id} not found.")
            incident = db.query(Incident).filter(Incident.emergency_id == emergency.id).first()
            if incident and incident.status != "DISPATCH_APPROVED":
                raise AssignmentConflictError(
                    f"Linked incident #{incident.id} must be 'DISPATCH_APPROVED' (current: '{incident.status}')."
                )
        else:
            raise ValueError("Either incident_id or emergency_id must be provided.")

        if emergency.status != "PENDING" or emergency.assigned_ambulance_id is not None:
            raise AssignmentConflictError(
                f"Emergency #{emergency.id} is not eligible for assignment (status='{emergency.status}')."
            )

        # 2. Validate ambulance eligibility
        ambulance = db.query(Ambulance).filter(Ambulance.id == ambulance_id).first()
        if not ambulance:
            raise AssignmentNotFoundError(f"Ambulance #{ambulance_id} not found.")
        if not ambulance.is_active:
            raise AssignmentConflictError(
                f"Ambulance '{ambulance.ambulance_code or ambulance.registration_number}' is inactive."
            )
        if ambulance.approval_status != "APPROVED":
            raise AssignmentConflictError(
                f"Ambulance '{ambulance.ambulance_code or ambulance.registration_number}' has approval status '{ambulance.approval_status}'."
            )
        if ambulance.status != "AVAILABLE":
            raise AssignmentConflictError(
                f"Ambulance '{ambulance.ambulance_code or ambulance.registration_number}' is currently '{ambulance.status}' and not AVAILABLE."
            )
        existing_active = (
            db.query(Assignment)
            .filter(Assignment.ambulance_id == ambulance.id, Assignment.status == "ACTIVE")
            .first()
        )
        if existing_active:
            raise AssignmentConflictError(
                f"Ambulance '{ambulance.ambulance_code or ambulance.registration_number}' already has an active assignment."
            )

        # 3. Validate destination hospital if supplied or already set
        resolved_hospital_id = hospital_id if hospital_id is not None else emergency.hospital_id
        hospital: Optional[Hospital] = None
        if resolved_hospital_id is not None:
            hospital = db.query(Hospital).filter(Hospital.id == resolved_hospital_id).first()
            if not hospital:
                raise AssignmentNotFoundError(f"Hospital #{resolved_hospital_id} not found.")
            if not hospital.is_active:
                raise AssignmentConflictError(f"Hospital '{hospital.name}' is inactive.")
            if hospital.approval_status != "APPROVED":
                raise AssignmentConflictError(
                    f"Hospital '{hospital.name}' has approval status '{hospital.approval_status}'."
                )
            if hospital.availability_status == "CLOSED":
                raise AssignmentConflictError(f"Hospital '{hospital.name}' is currently marked CLOSED.")

        now = utc_now()
        uid = _parse_int(actor.get("sub"))
        warnings = _collect_warnings(ambulance, hospital)

        try:
            # 4. Atomic conditional SQL updates to prevent concurrent double-booking
            amb_updated = (
                db.query(Ambulance)
                .filter(
                    Ambulance.id == ambulance.id,
                    Ambulance.status == "AVAILABLE",
                    Ambulance.is_active == True,
                    Ambulance.approval_status == "APPROVED",
                )
                .update({"status": "ASSIGNED", "last_updated": now}, synchronize_session="fetch")
            )
            if amb_updated == 0:
                db.rollback()
                raise AssignmentConflictError(
                    f"Ambulance '{ambulance.ambulance_code or ambulance.registration_number}' is no longer available for assignment."
                )

            em_updated = (
                db.query(Emergency)
                .filter(
                    Emergency.id == emergency.id,
                    Emergency.status == "PENDING",
                    Emergency.assigned_ambulance_id.is_(None),
                )
                .update(
                    {
                        "assigned_ambulance_id": ambulance.id,
                        "hospital_id": hospital.id if hospital else None,
                        "hospital_acceptance_status": "PENDING_ACCEPTANCE" if hospital else "NOT_ASSIGNED",
                        "status": "DISPATCHED",
                        "updated_at": now,
                    },
                    synchronize_session="fetch",
                )
            )
            if em_updated == 0:
                db.rollback()
                raise AssignmentConflictError(f"Emergency #{emergency.id} was already assigned.")

            assignment = Assignment(
                emergency_id=emergency.id,
                ambulance_id=ambulance.id,
                assignment_timestamp=now,
                status="ACTIVE",
            )
            db.add(assignment)
            db.flush()

            if incident:
                old_status = incident.status
                incident.status = "AMBULANCE_ASSIGNED"
                incident.updated_at = now
                db.add(
                    IncidentEvent(
                        incident_id=incident.id,
                        actor_user_id=uid,
                        actor_role=actor.get("role"),
                        from_status=old_status,
                        to_status="AMBULANCE_ASSIGNED",
                        note=(
                            notes.strip()
                            if notes and notes.strip()
                            else f"Assigned unit {ambulance.ambulance_code or ambulance.registration_number}"
                            + (f" and hospital {hospital.name}." if hospital else ".")
                        ),
                    )
                )

            # Notifications for ambulance staff, hospital, and citizen reporter
            is_sim = bool(incident and incident.source in {"ACCIDENT_SIMULATOR", "SIMULATED"})
            amb_recipient = f"Ambulance {ambulance.ambulance_code or ambulance.registration_number}"
            if ambulance.assigned_staff_user_id is not None:
                staff_user = db.query(User).filter(User.id == ambulance.assigned_staff_user_id).first()
                if staff_user:
                    amb_recipient = staff_user.email
            NotificationService.record_notification(
                db=db,
                recipient=amb_recipient,
                notification_type="AMBULANCE_ASSIGNMENT",
                message=(
                    f"Assigned unit {ambulance.ambulance_code or ambulance.registration_number} to Emergency #{emergency.id}"
                    + (f" ({incident.reference_code})." if incident else ".")
                ),
                emergency_id=emergency.id,
                allow_external=not is_sim,
            )

            if hospital is not None:
                NotificationService.record_notification(
                    db=db,
                    recipient=hospital.name,
                    notification_type="HOSPITAL_ALERT",
                    message=(
                        f"Incoming emergency #{emergency.id} routed via unit {ambulance.ambulance_code or ambulance.registration_number}."
                    ),
                    emergency_id=emergency.id,
                    hospital_id=hospital.id,
                    allow_external=not is_sim,
                )

            if incident and incident.reporter_user_id is not None:
                reporter = db.query(User).filter(User.id == incident.reporter_user_id).first()
                if reporter:
                    NotificationService.record_notification(
                        db=db,
                        recipient=reporter.email,
                        notification_type="INCIDENT_AMBULANCE_ASSIGNED",
                        message=f"Ambulance unit {ambulance.ambulance_code or ambulance.registration_number} has been assigned to your incident {incident.reference_code}.",
                        emergency_id=emergency.id,
                        allow_external=not is_sim,
                    )

            AuditService.record(
                db,
                action="AMBULANCE_ASSIGNED",
                entity_type="assignment",
                entity_id=assignment.id,
                actor=actor,
                after_state={
                    "assignment_id": assignment.id,
                    "emergency_id": emergency.id,
                    "incident_id": incident.id if incident else None,
                    "ambulance_id": ambulance.id,
                    "hospital_id": hospital.id if hospital else None,
                    "emergency_status": "DISPATCHED",
                },
                reason=notes,
                commit=False,
            )
            db.commit()
            db.refresh(assignment)
        except Exception:
            db.rollback()
            raise

        result = cls.serialize_assignment(db, assignment, warnings=warnings)
        ws_manager.broadcast_sync("AMBULANCE_DISPATCHED", result.model_dump(), db=db)
        if incident:
            refreshed_inc = IncidentService.get_incident_by_id(db, incident.id)
            ws_manager.broadcast_sync("INCIDENT_UPDATED", IncidentService.serialize_incident(db, refreshed_inc).model_dump(), db=db)
        return result

    @classmethod
    def list_assignments(
        cls,
        db: Session,
        *,
        actor: dict,
        status_filter: Optional[str] = None,
        ambulance_id: Optional[int] = None,
        emergency_id: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[V1AssignmentResponse], int]:
        role = actor.get("role")
        query = db.query(Assignment)

        if role == "Ambulance Staff":
            bound_id = _parse_int(actor.get("ambulance_id"))
            uid = _parse_int(actor.get("sub"))
            cred_id = (actor.get("credential_id") or "").strip()
            amb_ids = set()
            if bound_id is not None:
                amb_ids.add(bound_id)
            if uid is not None:
                for a in db.query(Ambulance).filter(Ambulance.assigned_staff_user_id == uid).all():
                    amb_ids.add(a.id)
            if cred_id:
                for a in db.query(Ambulance).filter((Ambulance.registration_number == cred_id) | (Ambulance.ambulance_code == cred_id)).all():
                    amb_ids.add(a.id)
            if not amb_ids:
                return [], 0
            query = query.filter(Assignment.ambulance_id.in_(amb_ids))
        elif role == "Hospital Staff":
            hosp_id = _parse_int(actor.get("hospital_id"))
            cred_id = (actor.get("credential_id") or "").strip()
            if hosp_id is None and cred_id:
                h = db.query(Hospital).filter(Hospital.hospital_code == cred_id).first()
                hosp_id = h.id if h else None
            if hosp_id is None:
                return [], 0
            query = query.join(Emergency, Assignment.emergency_id == Emergency.id).filter(Emergency.hospital_id == hosp_id)
        elif role != "Administrator":
            raise AssignmentPermissionError("Access denied: Role is not authorized to view operational assignments.")

        if status_filter:
            query = query.filter(Assignment.status == status_filter.strip().upper())
        if ambulance_id is not None:
            query = query.filter(Assignment.ambulance_id == ambulance_id)
        if emergency_id is not None:
            query = query.filter(Assignment.emergency_id == emergency_id)

        total = query.count()
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        rows = query.order_by(Assignment.id.desc()).offset(safe_offset).limit(safe_limit).all()
        return [cls.serialize_assignment(db, row) for row in rows], total
