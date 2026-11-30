from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.hospital_capacity_history import HospitalCapacityHistory
from app.models.resource_request_event import ResourceRequestEvent
from app.models.user import User
from app.schemas.hospital import (
    V1HospitalApprovalRequest,
    V1HospitalCapacityHistoryItem,
    V1HospitalCapacityUpdate,
    V1HospitalCreate,
    V1HospitalNetworkItem,
    V1HospitalOnboardingRequest,
    V1HospitalResponse,
    V1HospitalUpdate,
)
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.services.websocket_manager import ws_manager
from app.utils.datetime_utils import utc_now

ACTIVE_INCOMING_EMERGENCY_STATUSES = {"DISPATCHED", "EN_ROUTE", "AT_SCENE", "TRANSPORTING"}


class HospitalNotFoundError(ValueError):
    pass


class HospitalPermissionError(PermissionError):
    pass


class HospitalConflictError(ValueError):
    pass


def _parse_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _capacity_freshness(capacity_updated_at) -> Tuple[str, bool, Optional[int]]:
    if capacity_updated_at is None:
        return "UNREPORTED", True, None
    age = utc_now() - capacity_updated_at
    age_seconds = max(0, int(age.total_seconds()))
    if age > timedelta(minutes=settings.CAPACITY_STALE_MINUTES):
        return "STALE", True, age_seconds
    return "CURRENT", False, age_seconds


def _snapshot(hosp: Hospital) -> Dict[str, Any]:
    return {
        "hospital_code": hosp.hospital_code,
        "name": hosp.name,
        "is_active": hosp.is_active,
        "approval_status": hosp.approval_status,
        "availability_status": hosp.availability_status,
        "general_beds_total": hosp.general_beds_total,
        "general_beds_available": hosp.general_beds_available,
        "icu_beds_total": hosp.icu_beds_total,
        "icu_beds_available": hosp.icu_beds_available,
        "trauma_capacity_total": hosp.trauma_capacity_total,
        "trauma_capacity_available": hosp.trauma_capacity_available,
    }


class HospitalService:
    """Service managing hospital network profiles, approvals, live capacity validation, and history."""

    @staticmethod
    def serialize_hospital(db: Session, hosp: Hospital) -> V1HospitalResponse:
        freshness, is_stale, age_seconds = _capacity_freshness(hosp.capacity_updated_at)
        incoming_count = (
            db.query(Emergency)
            .filter(
                Emergency.hospital_id == hosp.id,
                Emergency.status.in_(ACTIVE_INCOMING_EMERGENCY_STATUSES),
            )
            .count()
        )
        return V1HospitalResponse(
            id=hosp.id,
            hospital_code=hosp.hospital_code,
            name=hosp.name,
            address=hosp.address,
            latitude=hosp.latitude,
            longitude=hosp.longitude,
            contact_information=hosp.contact_information,
            is_active=hosp.is_active,
            approval_status=hosp.approval_status,
            approval_notes=hosp.approval_notes,
            representative_name=hosp.representative_name,
            supporting_info=hosp.supporting_info,
            registered_by_user_id=hosp.registered_by_user_id,
            facilities=list(hosp.facilities or []),
            general_beds_total=hosp.general_beds_total,
            general_beds_available=hosp.general_beds_available,
            icu_beds_total=hosp.icu_beds_total,
            icu_beds_available=hosp.icu_beds_available,
            trauma_capacity_total=hosp.trauma_capacity_total,
            trauma_capacity_available=hosp.trauma_capacity_available,
            availability_status=hosp.availability_status,
            capacity_updated_at=hosp.capacity_updated_at,
            capacity_freshness=freshness,
            is_capacity_stale=is_stale,
            capacity_age_seconds=age_seconds,
            active_incoming_count=incoming_count,
            created_at=hosp.created_at,
        )

    @staticmethod
    def assert_hospital_access(hosp: Hospital, actor: dict) -> None:
        role = actor.get("role")
        if role == "Administrator":
            return
        if role == "Hospital Staff":
            uid = _parse_int(actor.get("sub"))
            bound_id = _parse_int(actor.get("hospital_id"))
            cred_id = (actor.get("credential_id") or "").strip()
            matches_id = bound_id is not None and bound_id == hosp.id
            matches_cred = bool(cred_id) and cred_id == hosp.hospital_code
            matches_reg = uid is not None and hosp.registered_by_user_id == uid
            if matches_id or matches_cred or matches_reg:
                return
            raise HospitalPermissionError("Access denied: You can only view or update your own hospital.")
        raise HospitalPermissionError("Access denied: Role is not authorized to access hospital network records.")

    @classmethod
    def get_hospital_by_id(cls, db: Session, hospital_id: int) -> Hospital:
        hosp = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not hosp:
            raise HospitalNotFoundError(f"Hospital #{hospital_id} not found.")
        return hosp

    @classmethod
    def list_hospitals(
        cls,
        db: Session,
        *,
        actor: dict,
        approval_status: Optional[str] = None,
        is_active: Optional[bool] = None,
        availability_status: Optional[str] = None,
        facility: Optional[str] = None,
        stale_only: Optional[bool] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Hospital], int]:
        role = actor.get("role")
        query = db.query(Hospital)

        if role == "Hospital Staff":
            uid = _parse_int(actor.get("sub"))
            bound_id = _parse_int(actor.get("hospital_id"))
            cred_id = (actor.get("credential_id") or "").strip()
            filters = []
            if bound_id is not None:
                filters.append(Hospital.id == bound_id)
            if cred_id:
                filters.append(Hospital.hospital_code == cred_id)
            if uid is not None:
                filters.append(Hospital.registered_by_user_id == uid)
            if not filters:
                return [], 0
            from sqlalchemy import or_
            query = query.filter(or_(*filters))
        elif role != "Administrator":
            raise HospitalPermissionError("Access denied: Role is not authorized to list hospital network records.")

        if approval_status:
            query = query.filter(Hospital.approval_status == approval_status.strip().upper())
        if is_active is not None:
            query = query.filter(Hospital.is_active == is_active)
        if availability_status:
            query = query.filter(Hospital.availability_status == availability_status.strip().upper())
        if search:
            term = f"%{search.strip()}%"
            query = query.filter(
                (Hospital.name.ilike(term))
                | (Hospital.hospital_code.ilike(term))
                | (Hospital.address.ilike(term))
            )

        rows = query.order_by(Hospital.id.asc()).all()

        if facility:
            fac_upper = facility.strip().upper()
            rows = [h for h in rows if fac_upper in {f.upper() for f in (h.facilities or [])}]
        if stale_only is not None:
            rows = [
                h for h in rows if _capacity_freshness(h.capacity_updated_at)[1] is stale_only
            ]

        total = len(rows)
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        return rows[safe_offset: safe_offset + safe_limit], total

    @classmethod
    def list_approved_network(cls, db: Session, *, actor: dict) -> List[V1HospitalNetworkItem]:
        """Sanitized read-only directory of administrator-approved active hospitals."""
        uid = _parse_int(actor.get("sub"))
        bound_id = _parse_int(actor.get("hospital_id"))
        cred_id = (actor.get("credential_id") or "").strip()
        rows = (
            db.query(Hospital)
            .filter(Hospital.approval_status == "APPROVED", Hospital.is_active.is_(True))
            .order_by(Hospital.id.asc())
            .all()
        )
        items: List[V1HospitalNetworkItem] = []
        for hosp in rows:
            freshness, is_stale, age_seconds = _capacity_freshness(hosp.capacity_updated_at)
            is_own = (
                (bound_id is not None and bound_id == hosp.id)
                or (bool(cred_id) and cred_id == hosp.hospital_code)
                or (uid is not None and hosp.registered_by_user_id == uid)
            )
            items.append(
                V1HospitalNetworkItem(
                    id=hosp.id,
                    hospital_code=hosp.hospital_code,
                    name=hosp.name,
                    address=hosp.address,
                    facilities=list(hosp.facilities or []),
                    approval_status=hosp.approval_status,
                    is_active=hosp.is_active,
                    is_own_hospital=is_own,
                    availability_status=hosp.availability_status,
                    general_beds_total=hosp.general_beds_total,
                    general_beds_available=hosp.general_beds_available,
                    icu_beds_total=hosp.icu_beds_total,
                    icu_beds_available=hosp.icu_beds_available,
                    trauma_capacity_total=hosp.trauma_capacity_total,
                    trauma_capacity_available=hosp.trauma_capacity_available,
                    capacity_updated_at=hosp.capacity_updated_at,
                    capacity_freshness=freshness,
                    is_capacity_stale=is_stale,
                    capacity_age_seconds=age_seconds,
                )
            )
        return items

    @classmethod
    def register_hospital(
        cls,
        db: Session,
        *,
        payload: V1HospitalCreate,
        actor: dict,
    ) -> Hospital:
        if db.query(Hospital).filter(Hospital.hospital_code == payload.hospital_code).first():
            raise HospitalConflictError(f"Hospital code '{payload.hospital_code}' already exists.")

        uid = _parse_int(actor.get("sub"))
        now = utc_now()
        has_live_capacity = payload.capacity_reported or (
            payload.availability_status != "UNKNOWN"
            or payload.general_beds_total > 0
            or payload.icu_beds_total > 0
            or payload.trauma_capacity_total > 0
        )

        hosp = Hospital(
            hospital_code=payload.hospital_code,
            name=payload.name,
            address=payload.address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            contact_information=payload.contact_information,
            representative_name=payload.representative_name.strip() if payload.representative_name else None,
            supporting_info=payload.supporting_info.strip() if payload.supporting_info else None,
            facilities=payload.facilities,
            is_active=payload.is_active,
            general_beds_total=payload.general_beds_total,
            general_beds_available=payload.general_beds_available,
            icu_beds_total=payload.icu_beds_total,
            icu_beds_available=payload.icu_beds_available,
            trauma_capacity_total=payload.trauma_capacity_total,
            trauma_capacity_available=payload.trauma_capacity_available,
            availability_status=payload.availability_status,
            capacity_updated_at=now if has_live_capacity else None,
            approval_status="APPROVED",
            registered_by_user_id=uid,
        )
        db.add(hosp)
        db.flush()

        if has_live_capacity:
            db.add(
                HospitalCapacityHistory(
                    hospital_id=hosp.id,
                    updated_by_user_id=uid,
                    general_beds_total=hosp.general_beds_total,
                    general_beds_available=hosp.general_beds_available,
                    icu_beds_total=hosp.icu_beds_total,
                    icu_beds_available=hosp.icu_beds_available,
                    trauma_capacity_total=hosp.trauma_capacity_total,
                    trauma_capacity_available=hosp.trauma_capacity_available,
                    availability_status=hosp.availability_status,
                    note="Initial capacity recorded at hospital registration.",
                    recorded_at=now,
                )
            )

        AuditService.record(
            db,
            action="HOSPITAL_REGISTERED",
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            after_state=_snapshot(hosp),
            commit=False,
        )
        db.commit()
        db.refresh(hosp)
        return hosp

    @classmethod
    def submit_onboarding_request(
        cls,
        db: Session,
        *,
        payload: V1HospitalOnboardingRequest,
        actor: dict,
    ) -> Hospital:
        if actor.get("role") not in {"Hospital Staff", "Administrator"}:
            raise HospitalPermissionError("Only Hospital Staff or Administrators can submit hospital registration requests.")

        if db.query(Hospital).filter(Hospital.hospital_code == payload.hospital_code).first():
            raise HospitalConflictError(f"Hospital code '{payload.hospital_code}' already exists.")

        uid = _parse_int(actor.get("sub"))
        staff_user = db.query(User).filter(User.id == uid).first() if uid is not None else None

        hosp = Hospital(
            hospital_code=payload.hospital_code,
            name=payload.name,
            address=payload.address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            contact_information=payload.contact_information,
            representative_name=payload.representative_name,
            supporting_info=payload.supporting_info.strip() if payload.supporting_info else None,
            facilities=payload.facilities,
            is_active=False,
            general_beds_total=payload.general_beds_total,
            general_beds_available=payload.general_beds_available,
            icu_beds_total=payload.icu_beds_total,
            icu_beds_available=payload.icu_beds_available,
            trauma_capacity_total=payload.trauma_capacity_total,
            trauma_capacity_available=payload.trauma_capacity_available,
            availability_status="UNKNOWN",
            capacity_updated_at=None,
            approval_status="SUBMITTED",
            approval_notes="Hospital registration request submitted for Administrator review.",
            registered_by_user_id=uid,
        )
        db.add(hosp)
        db.flush()

        if staff_user and staff_user.role == "Hospital Staff" and staff_user.hospital_id is None:
            staff_user.hospital_id = hosp.id

        db.add(
            ResourceRequestEvent(
                resource_type="HOSPITAL",
                resource_id=hosp.id,
                actor_user_id=uid,
                actor_role=actor.get("role") or "Hospital Staff",
                from_status=None,
                to_status="SUBMITTED",
                note=f"Hospital onboarding submitted ({hosp.hospital_code} - {hosp.name}).",
            )
        )
        AuditService.record(
            db,
            action="HOSPITAL_ONBOARDING_SUBMITTED",
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            after_state=_snapshot(hosp),
            commit=False,
        )
        NotificationService.record_notification(
            db=db,
            recipient="Administrator",
            hospital_id=hosp.id,
            notification_type="RESOURCE_ONBOARDING_SUBMITTED",
            message=f"New Hospital registration request {hosp.hospital_code} ({hosp.name}) awaiting review.",
            allow_external=False,
        )
        db.commit()
        db.refresh(hosp)
        serialized = cls.serialize_hospital(db, hosp)
        ws_manager.broadcast_sync("RESOURCE_REQUEST_UPDATED", serialized.model_dump(), db=db)
        if hosp.approval_status == "APPROVED" and hosp.is_active:
            ws_manager.broadcast_sync(
                "HOSPITAL_DIRECTORY_UPDATED",
                {
                    "hospital_id": hosp.id,
                    "hospital_code": hosp.hospital_code,
                    "availability_status": hosp.availability_status,
                    "capacity_updated_at": hosp.capacity_updated_at.isoformat() if hosp.capacity_updated_at else None,
                },
                db=db,
            )
        return hosp

    @classmethod
    def update_hospital(
        cls,
        db: Session,
        *,
        hospital_id: int,
        payload: V1HospitalUpdate,
        actor: dict,
    ) -> Hospital:
        hosp = cls.get_hospital_by_id(db, hospital_id)
        before = _snapshot(hosp)

        if payload.hospital_code is not None and payload.hospital_code != hosp.hospital_code:
            dup = db.query(Hospital).filter(Hospital.hospital_code == payload.hospital_code).first()
            if dup:
                raise HospitalConflictError(f"Hospital code '{payload.hospital_code}' already exists.")
            hosp.hospital_code = payload.hospital_code

        if payload.name is not None:
            hosp.name = payload.name.strip()
        if payload.address is not None:
            hosp.address = payload.address.strip()
        if payload.latitude is not None:
            hosp.latitude = payload.latitude
        if payload.longitude is not None:
            hosp.longitude = payload.longitude
        if payload.contact_information is not None:
            hosp.contact_information = payload.contact_information.strip()
        if payload.representative_name is not None:
            hosp.representative_name = payload.representative_name.strip() or None
        if payload.supporting_info is not None:
            hosp.supporting_info = payload.supporting_info.strip() or None
        if payload.facilities is not None:
            hosp.facilities = payload.facilities

        if payload.is_active is not None and payload.is_active != hosp.is_active:
            if not payload.is_active:
                incoming = (
                    db.query(Emergency)
                    .filter(
                        Emergency.hospital_id == hosp.id,
                        Emergency.status.in_(ACTIVE_INCOMING_EMERGENCY_STATUSES),
                    )
                    .first()
                )
                if incoming:
                    raise HospitalConflictError(
                        f"Cannot deactivate hospital '{hosp.name}' while active incoming emergencies are routed to it."
                    )
            hosp.is_active = payload.is_active

        action = "HOSPITAL_UPDATED"
        if hosp.is_active != before["is_active"]:
            action = "HOSPITAL_REACTIVATED" if hosp.is_active else "HOSPITAL_DEACTIVATED"

        AuditService.record(
            db,
            action=action,
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(hosp),
            commit=False,
        )
        db.commit()
        db.refresh(hosp)
        return hosp

    @classmethod
    def set_approval_status(
        cls,
        db: Session,
        *,
        hospital_id: int,
        payload: V1HospitalApprovalRequest,
        actor: dict,
    ) -> Hospital:
        hosp = cls.get_hospital_by_id(db, hospital_id)
        target_approval = payload.approval_status
        clean_note = (payload.notes or "").strip()

        if target_approval in {"REJECTED", "MORE_INFORMATION_REQUESTED", "SUSPENDED"} and len(clean_note) < 3:
            raise ValueError(f"{target_approval} requires an explicit reason or prompt in notes (min 3 chars).")

        if target_approval in {"REJECTED", "SUSPENDED"}:
            incoming = (
                db.query(Emergency)
                .filter(
                    Emergency.hospital_id == hosp.id,
                    Emergency.status.in_(ACTIVE_INCOMING_EMERGENCY_STATUSES),
                )
                .first()
            )
            if incoming:
                raise HospitalConflictError(f"Cannot set hospital to {target_approval} with active incoming emergencies.")

        before = _snapshot(hosp)
        prev_approval = hosp.approval_status
        hosp.approval_status = target_approval
        hosp.approval_notes = clean_note or None

        if target_approval == "APPROVED":
            hosp.is_active = True
        elif target_approval in {"REJECTED", "SUSPENDED"}:
            hosp.is_active = False
            hosp.availability_status = "CLOSED"
        else:
            hosp.is_active = False

        uid = _parse_int(actor.get("sub"))
        db.add(
            ResourceRequestEvent(
                resource_type="HOSPITAL",
                resource_id=hosp.id,
                actor_user_id=uid,
                actor_role=actor.get("role") or "Administrator",
                from_status=prev_approval,
                to_status=target_approval,
                note=clean_note or f"Hospital approval status updated to {target_approval}.",
            )
        )

        AuditService.record(
            db,
            action=f"HOSPITAL_{target_approval}",
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(hosp),
            reason=hosp.approval_notes,
            commit=False,
        )

        recipient_user = (
            db.query(User).filter(User.id == hosp.registered_by_user_id).first()
            if hosp.registered_by_user_id is not None
            else None
        )
        recipient = recipient_user.email if recipient_user else hosp.name
        NotificationService.record_notification(
            db=db,
            recipient=recipient,
            hospital_id=hosp.id,
            notification_type=f"RESOURCE_{target_approval}",
            message=f"Hospital {hosp.hospital_code or hosp.name} status updated to {target_approval}."
            + (f" Note: {clean_note}" if clean_note else ""),
            allow_external=False,
        )

        db.commit()
        db.refresh(hosp)
        serialized = cls.serialize_hospital(db, hosp)
        ws_manager.broadcast_sync("RESOURCE_REQUEST_UPDATED", serialized.model_dump(), db=db)
        if hosp.approval_status == "APPROVED" and hosp.is_active:
            ws_manager.broadcast_sync(
                "HOSPITAL_DIRECTORY_UPDATED",
                {
                    "hospital_id": hosp.id,
                    "hospital_code": hosp.hospital_code,
                    "availability_status": hosp.availability_status,
                    "capacity_updated_at": hosp.capacity_updated_at.isoformat() if hosp.capacity_updated_at else None,
                },
                db=db,
            )
        return hosp

    @classmethod
    def assign_staff(
        cls,
        db: Session,
        *,
        hospital_id: int,
        user_id: Optional[int],
        reassign: bool = False,
        actor: dict,
    ) -> Hospital:
        hosp = cls.get_hospital_by_id(db, hospital_id)
        if user_id is not None and hosp.approval_status != "APPROVED":
            raise HospitalConflictError(
                f"Hospital '{hosp.hospital_code or hosp.name}' must be APPROVED before binding operational staff."
            )
        before = {"registered_by_user_id": hosp.registered_by_user_id}
        displaced_user = None
        action = "HOSPITAL_STAFF_ASSIGNED"

        if user_id is None:
            if hosp.registered_by_user_id is not None:
                old_user = db.query(User).filter(User.id == hosp.registered_by_user_id).first()
                if old_user and old_user.hospital_id == hosp.id:
                    old_user.hospital_id = None
                    displaced_user = old_user
                hosp.registered_by_user_id = None
            reason = "Staff unassigned from hospital."
            action = "HOSPITAL_STAFF_UNASSIGNED"
        else:
            staff_user = db.query(User).filter(User.id == user_id).first()
            if not staff_user:
                raise HospitalNotFoundError(f"User #{user_id} not found.")
            if staff_user.role != "Hospital Staff":
                raise HospitalConflictError(f"User #{user_id} has role '{staff_user.role}', expected 'Hospital Staff'.")
            if not staff_user.is_active:
                raise HospitalConflictError(f"User #{user_id} is deactivated.")

            reassigned = staff_user.hospital_id is not None and staff_user.hospital_id != hosp.id
            if reassigned:
                if not reassign:
                    raise HospitalConflictError(
                        f"Hospital Staff user #{staff_user.id} is already bound to hospital #{staff_user.hospital_id}. Enable reassign to transfer."
                    )
                incoming = (
                    db.query(Emergency)
                    .filter(
                        Emergency.hospital_id == staff_user.hospital_id,
                        Emergency.status.in_(ACTIVE_INCOMING_EMERGENCY_STATUSES),
                    )
                    .first()
                )
                if incoming:
                    raise HospitalConflictError(
                        f"Cannot reassign Hospital Staff user #{staff_user.id} while hospital #{staff_user.hospital_id} has active incoming emergencies."
                    )
                old_hosp = db.query(Hospital).filter(Hospital.id == staff_user.hospital_id).first()
                if old_hosp and old_hosp.registered_by_user_id == staff_user.id:
                    old_hosp.registered_by_user_id = None

            if hosp.registered_by_user_id is not None and hosp.registered_by_user_id != staff_user.id:
                prev_user = db.query(User).filter(User.id == hosp.registered_by_user_id).first()
                if prev_user and prev_user.hospital_id == hosp.id:
                    prev_user.hospital_id = None
                    displaced_user = prev_user

            staff_user.hospital_id = hosp.id
            if hosp.hospital_code:
                staff_user.credential_id = hosp.hospital_code
            hosp.registered_by_user_id = staff_user.id
            action = "HOSPITAL_STAFF_REASSIGNED" if reassigned else "HOSPITAL_STAFF_ASSIGNED"
            reason = (
                f"{'Reassigned' if reassigned else 'Assigned'} Hospital Staff user #{staff_user.id} "
                f"({staff_user.email}) to {hosp.hospital_code or hosp.name}."
            )
            NotificationService.record_notification(
                db=db,
                recipient=staff_user.email,
                hospital_id=hosp.id,
                notification_type="RESOURCE_STAFF_BOUND",
                message=f"You have been assigned to Hospital {hosp.hospital_code or hosp.name}.",
                allow_external=False,
            )

        if displaced_user is not None:
            NotificationService.record_notification(
                db=db,
                recipient=displaced_user.email,
                hospital_id=hosp.id,
                notification_type="RESOURCE_STAFF_UNBOUND",
                message=f"Your assignment to Hospital {hosp.hospital_code or hosp.name} was updated by an Administrator.",
                allow_external=False,
            )

        AuditService.record(
            db,
            action=action,
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            before_state=before,
            after_state={"registered_by_user_id": hosp.registered_by_user_id},
            reason=reason,
            commit=False,
        )
        db.commit()
        db.refresh(hosp)
        return hosp

    @classmethod
    def update_capacity(
        cls,
        db: Session,
        *,
        hospital_id: int,
        payload: V1HospitalCapacityUpdate,
        actor: dict,
    ) -> Hospital:
        hosp = cls.get_hospital_by_id(db, hospital_id)
        cls.assert_hospital_access(hosp, actor)

        if not hosp.is_active or hosp.approval_status != "APPROVED":
            raise HospitalConflictError(
                f"Hospital must be approved and active before publishing operational capacity (current: {hosp.approval_status})."
            )

        before = _snapshot(hosp)
        uid = _parse_int(actor.get("sub"))
        now = utc_now()

        hosp.general_beds_total = payload.general_beds_total
        hosp.general_beds_available = payload.general_beds_available
        hosp.icu_beds_total = payload.icu_beds_total
        hosp.icu_beds_available = payload.icu_beds_available
        hosp.trauma_capacity_total = payload.trauma_capacity_total
        hosp.trauma_capacity_available = payload.trauma_capacity_available
        hosp.availability_status = payload.availability_status
        hosp.capacity_updated_at = now

        history_row = HospitalCapacityHistory(
            hospital_id=hosp.id,
            updated_by_user_id=uid,
            general_beds_total=payload.general_beds_total,
            general_beds_available=payload.general_beds_available,
            icu_beds_total=payload.icu_beds_total,
            icu_beds_available=payload.icu_beds_available,
            trauma_capacity_total=payload.trauma_capacity_total,
            trauma_capacity_available=payload.trauma_capacity_available,
            availability_status=payload.availability_status,
            note=(payload.note or "").strip() or None,
            recorded_at=now,
        )
        db.add(history_row)

        AuditService.record(
            db,
            action="HOSPITAL_CAPACITY_UPDATED",
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(hosp),
            reason=(payload.note or "").strip() or None,
            commit=False,
        )
        db.commit()
        db.refresh(hosp)

        serialized = cls.serialize_hospital(db, hosp)
        ws_manager.broadcast_sync("HOSPITAL_CAPACITY_UPDATED", serialized.model_dump(), db=db)
        ws_manager.broadcast_sync(
            "HOSPITAL_DIRECTORY_UPDATED",
            {
                "hospital_id": hosp.id,
                "hospital_code": hosp.hospital_code,
                "availability_status": hosp.availability_status,
                "capacity_updated_at": hosp.capacity_updated_at.isoformat() if hosp.capacity_updated_at else None,
            },
            db=db,
        )
        return hosp

    @classmethod
    def get_capacity_history(
        cls,
        db: Session,
        *,
        hospital_id: int,
        actor: dict,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[V1HospitalCapacityHistoryItem], int]:
        hosp = cls.get_hospital_by_id(db, hospital_id)
        cls.assert_hospital_access(hosp, actor)

        query = db.query(HospitalCapacityHistory).filter(HospitalCapacityHistory.hospital_id == hosp.id)
        total = query.count()
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        rows = (
            query.order_by(HospitalCapacityHistory.recorded_at.desc(), HospitalCapacityHistory.id.desc())
            .offset(safe_offset)
            .limit(safe_limit)
            .all()
        )
        return [V1HospitalCapacityHistoryItem.model_validate(r) for r in rows], total
