from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.accident import Accident
from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent
from app.models.route import RouteInfo
from app.models.user import User
from app.services.audit_service import AuditService
from app.services.fleet_service import _location_freshness
from app.services.hospital_service import _capacity_freshness
from app.services.notification_service import NotificationService
from app.services.traffic_service import TrafficService
from app.services.websocket_manager import ws_manager
from app.utils.datetime_utils import utc_now


class HandoverNotFoundError(ValueError):
    pass


class HandoverPermissionError(PermissionError):
    pass


class HandoverConflictError(ValueError):
    pass


def _parse_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _resolve_hospital_scope_id(db: Session, actor: dict) -> Optional[int]:
    hosp_id = _parse_int(actor.get("hospital_id"))
    if hosp_id is not None:
        return hosp_id
    cred = (actor.get("credential_id") or "").strip()
    if cred:
        hosp = db.query(Hospital).filter(Hospital.hospital_code == cred).first()
        if hosp:
            return hosp.id
    return None


def _resolve_ambulance_scope_id(db: Session, actor: dict) -> Optional[int]:
    amb_id = _parse_int(actor.get("ambulance_id"))
    if amb_id is not None:
        return amb_id
    uid = _parse_int(actor.get("sub"))
    if uid is not None:
        amb = db.query(Ambulance).filter(Ambulance.assigned_staff_user_id == uid).first()
        if amb:
            return amb.id
    cred = (actor.get("credential_id") or "").strip()
    if cred:
        amb = (
            db.query(Ambulance)
            .filter((Ambulance.registration_number == cred) | (Ambulance.ambulance_code == cred))
            .first()
        )
        if amb:
            return amb.id
    return None


class HandoverService:
    """Manages hospital incoming patient visibility, explicit accept/reject, and patient handover."""

    @staticmethod
    def serialize_mission(db: Session, em: Emergency) -> Dict[str, Any]:
        amb = (
            db.query(Ambulance).filter(Ambulance.id == em.assigned_ambulance_id).first()
            if em.assigned_ambulance_id
            else None
        )
        hosp = db.query(Hospital).filter(Hospital.id == em.hospital_id).first() if em.hospital_id else None
        inc = db.query(Incident).filter(Incident.emergency_id == em.id).first()
        acc = db.query(Accident).filter(Accident.id == em.accident_id).first() if em.accident_id else None
        route = db.query(RouteInfo).filter(RouteInfo.emergency_id == em.id).first()
        assign = (
            db.query(Assignment)
            .filter(Assignment.emergency_id == em.id)
            .order_by(Assignment.id.desc())
            .first()
        )

        amb_payload = None
        if amb:
            fresh, stale, _ = _location_freshness(amb.last_location_at)
            amb_payload = {
                "id": amb.id,
                "ambulance_code": amb.ambulance_code,
                "registration_number": amb.registration_number,
                "vehicle_type": amb.vehicle_type,
                "status": amb.status,
                "latitude": amb.latitude,
                "longitude": amb.longitude,
                "last_location_at": amb.last_location_at.isoformat() if amb.last_location_at else None,
                "location_freshness": fresh,
                "is_location_stale": stale,
            }

        hosp_payload = None
        if hosp:
            cap_fresh, cap_stale, _ = _capacity_freshness(hosp.capacity_updated_at)
            hosp_payload = {
                "id": hosp.id,
                "hospital_code": hosp.hospital_code,
                "name": hosp.name,
                "address": hosp.address,
                "latitude": hosp.latitude,
                "longitude": hosp.longitude,
                "availability_status": hosp.availability_status,
                "capacity_freshness": cap_fresh,
                "is_capacity_stale": cap_stale,
            }

        inc_payload = None
        if inc:
            inc_payload = {
                "id": inc.id,
                "reference_code": inc.reference_code,
                "category": inc.category,
                "severity": inc.severity,
                "description": inc.description,
                "status": inc.status,
                "latitude": inc.latitude,
                "longitude": inc.longitude,
                "address_label": inc.address_label,
                "incident_timestamp": inc.incident_timestamp.isoformat(),
            }
        elif acc:
            inc_payload = {
                "id": None,
                "reference_code": f"ML-ACC-{acc.id}",
                "category": "ROAD_CRASH",
                "severity": "HIGH" if acc.accident_probability >= 0.7 else "MODERATE",
                "description": "Vehicle telemetry incident",
                "status": em.status,
                "latitude": acc.latitude,
                "longitude": acc.longitude,
                "address_label": None,
                "incident_timestamp": acc.timestamp.isoformat(),
            }

        route_payload = None
        if route:
            geom = route.route_geometry or {}
            coords = geom.get("coordinates", []) if isinstance(geom, dict) else []
            route_payload = {
                "distance_km": route.distance_km,
                "estimated_duration_minutes": route.estimated_duration_minutes,
                "source": route.source,
                "route_geometry": geom,
                "leaflet_latlngs": [[pt[1], pt[0]] for pt in coords if isinstance(pt, (list, tuple)) and len(pt) >= 2],
            }

        return {
            "emergency_id": em.id,
            "emergency_status": em.status,
            "hospital_acceptance_status": em.hospital_acceptance_status,
            "hospital_acceptance_notes": em.hospital_acceptance_notes,
            "hospital_responded_at": em.hospital_responded_at.isoformat() if em.hospital_responded_at else None,
            "handover_at": em.handover_at.isoformat() if em.handover_at else None,
            "handover_notes": em.handover_notes,
            "handover_ready": (
                em.status not in {"COMPLETED", "CANCELLED"}
                and em.hospital_acceptance_status == "ACCEPTED"
                and amb is not None
                and amb.status == "AT_HOSPITAL"
                and assign is not None
                and assign.status == "ACTIVE"
            ),
            "assignment_id": assign.id if assign else None,
            "assignment_status": assign.status if assign else None,
            "ambulance": amb_payload,
            "hospital": hosp_payload,
            "incident": inc_payload,
            "route": route_payload,
            "created_at": em.created_at.isoformat(),
            "updated_at": em.updated_at.isoformat(),
        }

    @classmethod
    def list_incoming_for_hospital(
        cls,
        db: Session,
        *,
        actor: dict,
        hospital_id: Optional[int] = None,
        include_completed: bool = True,
    ) -> List[Dict[str, Any]]:
        role = actor.get("role")
        query = db.query(Emergency)

        if role == "Hospital Staff":
            own_hosp_id = _resolve_hospital_scope_id(db, actor)
            if own_hosp_id is None:
                return []
            if hospital_id is not None and hospital_id != own_hosp_id:
                raise HandoverPermissionError("Access denied: Cannot view incoming cases for another hospital.")
            query = query.filter(Emergency.hospital_id == own_hosp_id)
        elif role == "Administrator":
            if hospital_id is not None:
                query = query.filter(Emergency.hospital_id == hospital_id)
            else:
                query = query.filter(Emergency.hospital_id.isnot(None))
        else:
            raise HandoverPermissionError("Access denied.")

        if not include_completed:
            query = query.filter(Emergency.status.notin_(["COMPLETED", "CANCELLED"]))

        rows = query.order_by(Emergency.updated_at.desc(), Emergency.id.desc()).all()
        return [cls.serialize_mission(db, row) for row in rows]

    @classmethod
    def list_missions_for_ambulance(
        cls,
        db: Session,
        *,
        actor: dict,
        include_completed: bool = True,
    ) -> List[Dict[str, Any]]:
        role = actor.get("role")
        query = db.query(Emergency)
        if role == "Ambulance Staff":
            own_amb_id = _resolve_ambulance_scope_id(db, actor)
            if own_amb_id is None:
                return []
            query = query.filter(Emergency.assigned_ambulance_id == own_amb_id)
        elif role == "Administrator":
            query = query.filter(Emergency.assigned_ambulance_id.isnot(None))
        else:
            raise HandoverPermissionError("Access denied.")

        if not include_completed:
            query = query.filter(Emergency.status.notin_(["COMPLETED", "CANCELLED"]))

        rows = query.order_by(Emergency.updated_at.desc(), Emergency.id.desc()).all()
        return [cls.serialize_mission(db, row) for row in rows]

    @classmethod
    def _assert_hospital_ownership(cls, db: Session, em: Emergency, actor: dict) -> Hospital:
        if em.hospital_id is None:
            raise HandoverConflictError("No destination hospital is currently assigned to this emergency.")
        hosp = db.query(Hospital).filter(Hospital.id == em.hospital_id).first()
        if not hosp:
            raise HandoverNotFoundError(f"Assigned hospital #{em.hospital_id} not found.")

        role = actor.get("role")
        if role == "Administrator":
            return hosp
        if role == "Hospital Staff":
            own_hosp_id = _resolve_hospital_scope_id(db, actor)
            if own_hosp_id is not None and own_hosp_id == hosp.id:
                return hosp
        raise HandoverPermissionError("Access denied: You can only accept, reject, or hand over patients at your own hospital.")

    @classmethod
    def accept_incoming_patient(
        cls,
        db: Session,
        *,
        emergency_id: int,
        notes: Optional[str],
        actor: dict,
    ) -> Dict[str, Any]:
        em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
        if not em:
            raise HandoverNotFoundError(f"Emergency #{emergency_id} not found.")
        hosp = cls._assert_hospital_ownership(db, em, actor)

        if em.status in {"COMPLETED", "CANCELLED"} or em.hospital_acceptance_status == "HANDED_OVER":
            raise HandoverConflictError(f"Cannot accept emergency #{em.id} in status '{em.status}'.")

        before = {"hospital_id": em.hospital_id, "hospital_acceptance_status": em.hospital_acceptance_status}
        uid = _parse_int(actor.get("sub"))
        now = utc_now()

        em.hospital_acceptance_status = "ACCEPTED"
        em.hospital_acceptance_notes = (notes or "").strip() or "Incoming emergency patient accepted."
        em.hospital_responded_by_user_id = uid
        em.hospital_responded_at = now
        em.updated_at = now

        inc = db.query(Incident).filter(Incident.emergency_id == em.id).first()
        if inc:
            db.add(
                IncidentEvent(
                    incident_id=inc.id,
                    actor_user_id=uid,
                    actor_role=actor.get("role"),
                    from_status=inc.status,
                    to_status=inc.status,
                    note=f"Hospital '{hosp.name}' accepted incoming patient: {em.hospital_acceptance_notes}",
                )
            )

        cls._notify_parties(
            db,
            em=em,
            inc=inc,
            hosp=hosp,
            notif_type="HOSPITAL_PATIENT_ACCEPTED",
            message=f"Hospital '{hosp.name}' accepted incoming Emergency #{em.id}.",
        )
        AuditService.record(
            db,
            action="HOSPITAL_PATIENT_ACCEPTED",
            entity_type="emergency",
            entity_id=em.id,
            actor=actor,
            before_state=before,
            after_state={"hospital_id": hosp.id, "hospital_acceptance_status": "ACCEPTED"},
            reason=em.hospital_acceptance_notes,
            commit=False,
        )
        db.commit()
        db.refresh(em)

        payload = cls.serialize_mission(db, em)
        ws_manager.broadcast_sync(
            "HOSPITAL_ACCEPTANCE_UPDATED",
            payload,
            db=db,
            scope={"emergency_id": em.id, "hospital_ids": [hosp.id]},
        )
        return payload

    @classmethod
    def reject_incoming_patient(
        cls,
        db: Session,
        *,
        emergency_id: int,
        reason: str,
        actor: dict,
    ) -> Dict[str, Any]:
        clean_reason = (reason or "").strip()
        if len(clean_reason) < 3:
            raise ValueError("Rejecting an incoming patient requires an explicit reason.")

        em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
        if not em:
            raise HandoverNotFoundError(f"Emergency #{emergency_id} not found.")
        hosp = cls._assert_hospital_ownership(db, em, actor)

        if em.status in {"COMPLETED", "CANCELLED"} or em.hospital_acceptance_status == "HANDED_OVER":
            raise HandoverConflictError(f"Cannot reject emergency #{em.id} in status '{em.status}'.")

        before = {"hospital_id": hosp.id, "hospital_acceptance_status": em.hospital_acceptance_status}
        uid = _parse_int(actor.get("sub"))
        now = utc_now()

        # Clear rejecting hospital destination without cancelling incident/emergency or releasing ambulance
        em.hospital_acceptance_status = "REJECTED"
        em.hospital_acceptance_notes = f"[{hosp.hospital_code or hosp.name}] {clean_reason}"
        em.hospital_responded_by_user_id = uid
        em.hospital_responded_at = now
        em.hospital_id = None
        em.updated_at = now

        inc = db.query(Incident).filter(Incident.emergency_id == em.id).first()
        if inc:
            db.add(
                IncidentEvent(
                    incident_id=inc.id,
                    actor_user_id=uid,
                    actor_role=actor.get("role"),
                    from_status=inc.status,
                    to_status=inc.status,
                    note=f"Hospital '{hosp.name}' rejected patient transfer: {clean_reason}. Requires alternative hospital assignment.",
                )
            )

        cls._notify_parties(
            db,
            em=em,
            inc=inc,
            hosp=hosp,
            notif_type="HOSPITAL_PATIENT_REJECTED",
            message=f"Hospital '{hosp.name}' rejected incoming Emergency #{em.id}: {clean_reason}. Administrator hospital reassignment required.",
            include_admin=True,
        )
        AuditService.record(
            db,
            action="HOSPITAL_PATIENT_REJECTED",
            entity_type="emergency",
            entity_id=em.id,
            actor=actor,
            before_state=before,
            after_state={"hospital_id": None, "hospital_acceptance_status": "REJECTED"},
            reason=clean_reason,
            commit=False,
        )
        db.commit()
        db.refresh(em)

        payload = cls.serialize_mission(db, em)
        ws_manager.broadcast_sync(
            "HOSPITAL_ACCEPTANCE_UPDATED",
            payload,
            db=db,
            scope={"emergency_id": em.id, "hospital_ids": [hosp.id]},
        )
        return payload

    @classmethod
    def confirm_handover(
        cls,
        db: Session,
        *,
        emergency_id: int,
        notes: Optional[str],
        actor: dict,
    ) -> Dict[str, Any]:
        em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
        if not em:
            raise HandoverNotFoundError(f"Emergency #{emergency_id} not found.")
        hosp = cls._assert_hospital_ownership(db, em, actor)

        if em.status in {"COMPLETED", "CANCELLED"} or em.hospital_acceptance_status == "HANDED_OVER":
            raise HandoverConflictError(f"Emergency #{em.id} is already in terminal state '{em.status}'.")

        if em.hospital_acceptance_status != "ACCEPTED":
            raise HandoverConflictError(
                f"Hospital must explicitly accept the patient before confirming handover (current acceptance status: '{em.hospital_acceptance_status}')."
            )

        if em.assigned_ambulance_id is None:
            raise HandoverConflictError("No ambulance is assigned to this emergency.")

        amb = db.query(Ambulance).filter(Ambulance.id == em.assigned_ambulance_id).first()
        assign = (
            db.query(Assignment)
            .filter(
                Assignment.emergency_id == em.id,
                Assignment.ambulance_id == em.assigned_ambulance_id,
                Assignment.status == "ACTIVE",
            )
            .first()
        )
        if not amb or not assign:
            raise HandoverConflictError("No valid active ambulance assignment exists for handover.")

        if amb.status != "AT_HOSPITAL":
            raise HandoverConflictError(
                f"Patient handover is only allowed once assigned ambulance is AT_HOSPITAL (current ambulance status: '{amb.status}')."
            )

        uid = _parse_int(actor.get("sub"))
        now = utc_now()
        clean_notes = (notes or "").strip() or f"Patient handover confirmed by {hosp.name}."
        before = {
            "emergency_status": em.status,
            "hospital_acceptance_status": em.hospital_acceptance_status,
            "ambulance_status": amb.status,
        }

        em.hospital_acceptance_status = "HANDED_OVER"
        em.handover_confirmed_by_user_id = uid
        em.handover_at = now
        em.handover_notes = clean_notes
        em.status = "COMPLETED"
        em.completion_timestamp = now
        em.updated_at = now

        assign.status = "COMPLETED"

        # Only release unit to AVAILABLE if no other active assignment exists for it
        other_active = (
            db.query(Assignment)
            .filter(
                Assignment.ambulance_id == amb.id,
                Assignment.status == "ACTIVE",
                Assignment.id != assign.id,
            )
            .first()
        )
        if not other_active and amb.is_active and amb.approval_status == "APPROVED":
            amb.status = "AVAILABLE"
            amb.last_updated = now

        inc = db.query(Incident).filter(Incident.emergency_id == em.id).first()
        if inc:
            old_inc_status = inc.status
            inc.status = "RESOLVED"
            inc.resolved_at = now
            inc.updated_at = now
            db.add(
                IncidentEvent(
                    incident_id=inc.id,
                    actor_user_id=uid,
                    actor_role=actor.get("role"),
                    from_status=old_inc_status,
                    to_status="RESOLVED",
                    note=clean_notes,
                )
            )

        cls._notify_parties(
            db,
            em=em,
            inc=inc,
            hosp=hosp,
            notif_type="PATIENT_HANDOVER_CONFIRMED",
            message=f"Patient handover confirmed at '{hosp.name}' for Emergency #{em.id}. Unit {amb.ambulance_code or amb.registration_number} released.",
        )
        AuditService.record(
            db,
            action="PATIENT_HANDOVER_CONFIRMED",
            entity_type="emergency",
            entity_id=em.id,
            actor=actor,
            before_state=before,
            after_state={
                "emergency_status": "COMPLETED",
                "hospital_acceptance_status": "HANDED_OVER",
                "ambulance_status": amb.status,
                "incident_status": inc.status if inc else None,
            },
            reason=clean_notes,
            commit=False,
        )
        db.commit()
        db.refresh(em)

        TrafficService.clear_green_corridor(em.id)
        payload = cls.serialize_mission(db, em)
        ws_manager.broadcast_sync(
            "PATIENT_HANDOVER_CONFIRMED",
            payload,
            db=db,
            scope={"emergency_id": em.id, "ambulance_ids": [amb.id], "hospital_ids": [hosp.id]},
        )
        return payload

    @staticmethod
    def _notify_parties(
        db: Session,
        *,
        em: Emergency,
        inc: Optional[Incident],
        hosp: Hospital,
        notif_type: str,
        message: str,
        include_admin: bool = False,
    ) -> None:
        if em.assigned_ambulance_id:
            amb = db.query(Ambulance).filter(Ambulance.id == em.assigned_ambulance_id).first()
            if amb:
                recipient = f"Ambulance {amb.ambulance_code or amb.registration_number}"
                if amb.assigned_staff_user_id:
                    staff = db.query(User).filter(User.id == amb.assigned_staff_user_id).first()
                    if staff:
                        recipient = staff.email
                NotificationService.record_notification(
                    db=db,
                    recipient=recipient,
                    notification_type=notif_type,
                    message=message,
                    emergency_id=em.id,
                    hospital_id=hosp.id,
                )

        NotificationService.record_notification(
            db=db,
            recipient=hosp.name,
            notification_type=notif_type,
            message=message,
            emergency_id=em.id,
            hospital_id=hosp.id,
        )

        if inc and inc.reporter_user_id:
            reporter = db.query(User).filter(User.id == inc.reporter_user_id).first()
            if reporter:
                NotificationService.record_notification(
                    db=db,
                    recipient=reporter.email,
                    notification_type=notif_type,
                    message=message,
                    emergency_id=em.id,
                    hospital_id=hosp.id,
                )

        if include_admin:
            NotificationService.record_notification(
                db=db,
                recipient="operations-command@sern.local",
                notification_type=notif_type,
                message=message,
                emergency_id=em.id,
                hospital_id=hosp.id,
            )
