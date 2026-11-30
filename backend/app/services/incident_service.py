from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy.orm import Session, joinedload

from app.models.accident import Accident
from app.models.ambulance import Ambulance
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent, IncidentMedia
from app.models.user import User
from app.schemas.incident import (
    IncidentCreateRequest,
    IncidentDispatchApproveRequest,
    IncidentEventResponse,
    IncidentMediaResponse,
    IncidentMoreInfoSubmitRequest,
    IncidentRejectRequest,
    IncidentReporterSummary,
    IncidentRequestInfoRequest,
    IncidentResponse,
    IncidentVerifyRequest,
    MLAdvisorySummary,
)
from app.services.audit_service import AuditService
from app.services.ml_service import MLService, ml_service
from app.services.notification_service import NotificationService
from app.services.upload_service import MAX_ATTACHMENTS_PER_INCIDENT, UploadService
from app.services.websocket_manager import ws_manager
from app.utils.datetime_utils import utc_now

TERMINAL_INCIDENT_STATUSES = {"REJECTED", "RESOLVED"}


class IncidentNotFoundError(ValueError):
    pass


class IncidentPermissionError(PermissionError):
    pass


class IncidentConflictError(ValueError):
    pass


def _parse_int_id(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _generate_reference_code() -> str:
    return f"INC-{utc_now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _snapshot(incident: Incident) -> Dict[str, Any]:
    return {
        "status": incident.status,
        "severity": incident.severity,
        "verification_reason": incident.verification_reason,
        "more_info_prompt": incident.more_info_prompt,
        "emergency_id": incident.emergency_id,
        "ml_accident_id": incident.ml_accident_id,
    }


def _resolve_staff_ambulance_id(db: Session, auth: dict) -> Optional[int]:
    amb_id = _parse_int_id(auth.get("ambulance_id"))
    if amb_id is not None:
        return amb_id
    cred_id = (auth.get("credential_id") or "").strip()
    if cred_id:
        amb = (
            db.query(Ambulance)
            .filter((Ambulance.registration_number == cred_id) | (Ambulance.ambulance_code == cred_id))
            .first()
        )
        if amb:
            return amb.id
    return None


def _resolve_staff_hospital_id(db: Session, auth: dict) -> Optional[int]:
    hosp_id = _parse_int_id(auth.get("hospital_id"))
    if hosp_id is not None:
        return hosp_id
    cred_id = (auth.get("credential_id") or "").strip()
    if cred_id:
        hosp = db.query(Hospital).filter(Hospital.hospital_code == cred_id).first()
        if hosp:
            return hosp.id
    return None


class IncidentService:
    """Service managing citizen incident reporting, verification queue, and ML advisory links."""

    @staticmethod
    def serialize_incident(db: Session, incident: Incident) -> IncidentResponse:
        reporter_summary = None
        if incident.reporter_user_id is not None:
            user = db.query(User).filter(User.id == incident.reporter_user_id).first()
            if user:
                reporter_summary = IncidentReporterSummary(id=user.id, name=user.name, email=user.email)

        ml_summary = None
        if incident.ml_accident_id is not None:
            acc = db.query(Accident).filter(Accident.id == incident.ml_accident_id).first()
            if acc:
                ml_summary = MLAdvisorySummary(
                    accident_id=acc.id,
                    accident_prediction=acc.accident_prediction,
                    accident_probability=acc.accident_probability,
                    model_threshold=acc.model_threshold,
                    vehicle_size=acc.vehicle_size,
                    gyro_is_hd=acc.gyro_is_hd,
                )

        em_status = None
        if incident.emergency_id is not None:
            em = db.query(Emergency).filter(Emergency.id == incident.emergency_id).first()
            if em:
                em_status = em.status

        media_items = [
            IncidentMediaResponse(
                id=m.id,
                incident_id=m.incident_id,
                filename=m.filename,
                content_type=m.content_type,
                file_size=m.file_size,
                download_url=f"/api/v1/incidents/{incident.id}/media/{m.id}",
                created_at=m.created_at,
            )
            for m in (incident.media or [])
        ]

        event_items = [IncidentEventResponse.model_validate(ev) for ev in (incident.events or [])]

        return IncidentResponse(
            id=incident.id,
            reference_code=incident.reference_code,
            source=incident.source,
            is_simulated=incident.source in {"ACCIDENT_SIMULATOR", "SIMULATED"},
            category=incident.category,
            severity=incident.severity,
            description=incident.description,
            incident_timestamp=incident.incident_timestamp,
            latitude=incident.latitude,
            longitude=incident.longitude,
            address_label=incident.address_label,
            status=incident.status,
            reporter_user_id=incident.reporter_user_id,
            ml_accident_id=incident.ml_accident_id,
            emergency_id=incident.emergency_id,
            emergency_status=em_status,
            verification_reason=incident.verification_reason,
            more_info_prompt=incident.more_info_prompt,
            reporter_follow_up=incident.reporter_follow_up,
            verified_by_user_id=incident.verified_by_user_id,
            verified_at=incident.verified_at,
            dispatch_approved_by_user_id=incident.dispatch_approved_by_user_id,
            dispatch_approved_at=incident.dispatch_approved_at,
            resolved_at=incident.resolved_at,
            created_at=incident.created_at,
            updated_at=incident.updated_at,
            reporter=reporter_summary,
            ml_advisory=ml_summary,
            media=media_items,
            events=event_items,
        )

    @classmethod
    def create_citizen_incident(
        cls,
        db: Session,
        *,
        payload: IncidentCreateRequest,
        actor: dict,
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> Incident:
        user_id = _parse_int_id(actor.get("sub"))
        if user_id is None:
            raise IncidentPermissionError("Valid authenticated citizen account is required.")

        now = utc_now()
        incident = Incident(
            reference_code=_generate_reference_code(),
            source="CITIZEN_REPORT",
            category=payload.category,
            severity=payload.severity,
            description=payload.description,
            incident_timestamp=payload.incident_timestamp or now,
            latitude=payload.latitude,
            longitude=payload.longitude,
            address_label=payload.address_label.strip() if payload.address_label else None,
            status="PENDING_VERIFICATION",
            reporter_user_id=user_id,
        )
        db.add(incident)
        db.flush()

        stored_paths: List[Path] = []
        try:
            db.add(
                IncidentEvent(
                    incident_id=incident.id,
                    actor_user_id=user_id,
                    actor_role=actor.get("role"),
                    from_status=None,
                    to_status="REPORTED",
                    note="Citizen submitted emergency report.",
                )
            )
            db.add(
                IncidentEvent(
                    incident_id=incident.id,
                    actor_user_id=user_id,
                    actor_role=actor.get("role"),
                    from_status="REPORTED",
                    to_status="PENDING_VERIFICATION",
                    note="Queued for administrator verification.",
                )
            )

            for item in attachments or []:
                saved = UploadService.validate_and_store_image(
                    incident_id=incident.id,
                    original_filename=item["filename"],
                    content_type=item["content_type"],
                    data=item["data"],
                )
                stored_paths.append(UploadService.resolve_safe_media_path(saved["storage_path"]))
                db.add(
                    IncidentMedia(
                        incident_id=incident.id,
                        filename=saved["filename"],
                        content_type=saved["content_type"],
                        file_size=saved["file_size"],
                        storage_path=saved["storage_path"],
                        uploaded_by_user_id=user_id,
                    )
                )

            AuditService.record(
                db,
                action="INCIDENT_REPORTED",
                entity_type="incident",
                entity_id=incident.id,
                actor=actor,
                after_state=_snapshot(incident),
                reason=f"Citizen report submitted ({incident.category}, {incident.severity})",
                commit=False,
            )
            db.commit()
        except Exception:
            db.rollback()
            for p in stored_paths:
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            raise

        refreshed = cls.get_incident_by_id(db, incident.id)
        serialized = cls.serialize_incident(db, refreshed)
        ws_manager.broadcast_sync("INCIDENT_REPORTED", serialized.model_dump())
        return refreshed

    @classmethod
    def get_incident_by_id(cls, db: Session, incident_id: int) -> Incident:
        incident = (
            db.query(Incident)
            .options(joinedload(Incident.media), joinedload(Incident.events))
            .filter(Incident.id == incident_id)
            .first()
        )
        if not incident:
            raise IncidentNotFoundError(f"Incident #{incident_id} not found.")
        return incident

    @classmethod
    def assert_incident_read_access(cls, db: Session, incident: Incident, actor: dict) -> None:
        role = actor.get("role")
        if role == "Administrator":
            return
        if role == "Public Citizen":
            uid = _parse_int_id(actor.get("sub"))
            if uid is None or incident.reporter_user_id != uid:
                raise IncidentPermissionError("Access denied: You can only view your own incident reports.")
            return
        if role == "Ambulance Staff":
            amb_id = _resolve_staff_ambulance_id(db, actor)
            if amb_id is None or incident.emergency_id is None:
                raise IncidentPermissionError("Access denied: Incident is not assigned to your ambulance unit.")
            em = db.query(Emergency).filter(Emergency.id == incident.emergency_id).first()
            if not em or em.assigned_ambulance_id != amb_id:
                raise IncidentPermissionError("Access denied: Incident is not assigned to your ambulance unit.")
            return
        if role == "Hospital Staff":
            hosp_id = _resolve_staff_hospital_id(db, actor)
            if hosp_id is None or incident.emergency_id is None:
                raise IncidentPermissionError("Access denied: Incident is not routed to your hospital.")
            em = db.query(Emergency).filter(Emergency.id == incident.emergency_id).first()
            if not em or em.hospital_id != hosp_id:
                raise IncidentPermissionError("Access denied: Incident is not routed to your hospital.")
            return
        raise IncidentPermissionError("Access denied.")

    @classmethod
    def list_incidents(
        cls,
        db: Session,
        *,
        actor: dict,
        status_filter: Optional[str] = None,
        source_filter: Optional[str] = None,
        category_filter: Optional[str] = None,
        severity_filter: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Incident], int]:
        role = actor.get("role")
        query = db.query(Incident).options(joinedload(Incident.media), joinedload(Incident.events))

        if role == "Public Citizen":
            uid = _parse_int_id(actor.get("sub"))
            if uid is None:
                return [], 0
            query = query.filter(Incident.reporter_user_id == uid)
        elif role == "Ambulance Staff":
            amb_id = _resolve_staff_ambulance_id(db, actor)
            if amb_id is None:
                return [], 0
            query = query.join(Emergency, Incident.emergency_id == Emergency.id).filter(
                Emergency.assigned_ambulance_id == amb_id
            )
        elif role == "Hospital Staff":
            hosp_id = _resolve_staff_hospital_id(db, actor)
            if hosp_id is None:
                return [], 0
            query = query.join(Emergency, Incident.emergency_id == Emergency.id).filter(
                Emergency.hospital_id == hosp_id
            )
        elif role != "Administrator":
            raise IncidentPermissionError("Access denied.")

        if status_filter:
            query = query.filter(Incident.status == status_filter.strip().upper())
        if source_filter:
            query = query.filter(Incident.source == source_filter.strip().upper())
        if category_filter:
            query = query.filter(Incident.category == category_filter.strip().upper())
        if severity_filter:
            query = query.filter(Incident.severity == severity_filter.strip().upper())
        if search:
            term = f"%{search.strip()}%"
            query = query.filter(
                (Incident.reference_code.ilike(term))
                | (Incident.description.ilike(term))
                | (Incident.address_label.ilike(term))
            )

        total = query.count()
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        rows = (
            query.order_by(Incident.created_at.desc(), Incident.id.desc())
            .offset(safe_offset)
            .limit(safe_limit)
            .all()
        )
        return rows, total

    @classmethod
    def attach_media(
        cls,
        db: Session,
        *,
        incident_id: int,
        actor: dict,
        attachments: List[Dict[str, Any]],
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        role = actor.get("role")
        uid = _parse_int_id(actor.get("sub"))

        if role == "Public Citizen":
            if uid is None or incident.reporter_user_id != uid:
                raise IncidentPermissionError("Access denied: You can only upload evidence to your own incident.")
        elif role != "Administrator":
            raise IncidentPermissionError("Access denied.")

        if incident.status in TERMINAL_INCIDENT_STATUSES:
            raise IncidentConflictError(
                f"Cannot upload evidence to a closed incident in status '{incident.status}'."
            )

        existing_count = db.query(IncidentMedia).filter(IncidentMedia.incident_id == incident.id).count()
        if existing_count + len(attachments) > MAX_ATTACHMENTS_PER_INCIDENT:
            raise IncidentConflictError(
                f"Maximum {MAX_ATTACHMENTS_PER_INCIDENT} attachments are permitted per incident."
            )

        stored_paths: List[Path] = []
        created_media_ids: List[str] = []
        try:
            for item in attachments:
                saved = UploadService.validate_and_store_image(
                    incident_id=incident.id,
                    original_filename=item["filename"],
                    content_type=item["content_type"],
                    data=item["data"],
                )
                stored_paths.append(UploadService.resolve_safe_media_path(saved["storage_path"]))
                media_row = IncidentMedia(
                    incident_id=incident.id,
                    filename=saved["filename"],
                    content_type=saved["content_type"],
                    file_size=saved["file_size"],
                    storage_path=saved["storage_path"],
                    uploaded_by_user_id=uid,
                )
                db.add(media_row)
                created_media_ids.append(saved["filename"])

            db.add(
                IncidentEvent(
                    incident_id=incident.id,
                    actor_user_id=uid,
                    actor_role=role,
                    from_status=incident.status,
                    to_status=incident.status,
                    note=f"Added {len(attachments)} supporting image attachment(s).",
                )
            )
            AuditService.record(
                db,
                action="INCIDENT_EVIDENCE_UPLOADED",
                entity_type="incident",
                entity_id=incident.id,
                actor=actor,
                after_state={"files_added": created_media_ids},
                commit=False,
            )
            incident.updated_at = utc_now()
            db.commit()
        except Exception:
            db.rollback()
            for p in stored_paths:
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            raise

        return cls.get_incident_by_id(db, incident.id)

    @classmethod
    def submit_more_info(
        cls,
        db: Session,
        *,
        incident_id: int,
        payload: IncidentMoreInfoSubmitRequest,
        actor: dict,
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        uid = _parse_int_id(actor.get("sub"))
        if actor.get("role") != "Public Citizen" or uid is None or incident.reporter_user_id != uid:
            raise IncidentPermissionError("Access denied: Only the reporting citizen can respond to this request.")

        if incident.status != "MORE_INFO_REQUESTED":
            raise IncidentConflictError(
                f"Cannot submit additional information while incident status is '{incident.status}'."
            )

        if attachments:
            existing_count = db.query(IncidentMedia).filter(IncidentMedia.incident_id == incident.id).count()
            if existing_count + len(attachments) > MAX_ATTACHMENTS_PER_INCIDENT:
                raise IncidentConflictError(
                    f"Maximum {MAX_ATTACHMENTS_PER_INCIDENT} attachments are permitted per incident."
                )

        before = _snapshot(incident)
        stored_paths: List[Path] = []
        try:
            for item in attachments or []:
                saved = UploadService.validate_and_store_image(
                    incident_id=incident.id,
                    original_filename=item["filename"],
                    content_type=item["content_type"],
                    data=item["data"],
                )
                stored_paths.append(UploadService.resolve_safe_media_path(saved["storage_path"]))
                db.add(
                    IncidentMedia(
                        incident_id=incident.id,
                        filename=saved["filename"],
                        content_type=saved["content_type"],
                        file_size=saved["file_size"],
                        storage_path=saved["storage_path"],
                        uploaded_by_user_id=uid,
                    )
                )

            incident.reporter_follow_up = payload.response_text
            if payload.address_label is not None:
                incident.address_label = payload.address_label.strip() or None
            if payload.severity is not None:
                incident.severity = payload.severity
            incident.status = "PENDING_VERIFICATION"
            incident.updated_at = utc_now()

            db.add(
                IncidentEvent(
                    incident_id=incident.id,
                    actor_user_id=uid,
                    actor_role=actor.get("role"),
                    from_status="MORE_INFO_REQUESTED",
                    to_status="PENDING_VERIFICATION",
                    note=f"Citizen follow-up: {payload.response_text}",
                )
            )
            AuditService.record(
                db,
                action="INCIDENT_MORE_INFO_SUBMITTED",
                entity_type="incident",
                entity_id=incident.id,
                actor=actor,
                before_state=before,
                after_state=_snapshot(incident),
                reason=payload.response_text,
                commit=False,
            )
            db.commit()
        except Exception:
            db.rollback()
            for p in stored_paths:
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            raise

        refreshed = cls.get_incident_by_id(db, incident.id)
        serialized = cls.serialize_incident(db, refreshed)
        ws_manager.broadcast_sync("INCIDENT_UPDATED", serialized.model_dump())
        return refreshed

    @classmethod
    def admin_verify(
        cls,
        db: Session,
        *,
        incident_id: int,
        payload: IncidentVerifyRequest,
        actor: dict,
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        if incident.status not in {"PENDING_VERIFICATION", "MORE_INFO_REQUESTED"}:
            raise IncidentConflictError(
                f"Cannot verify incident in status '{incident.status}'. Allowed only from PENDING_VERIFICATION or MORE_INFO_REQUESTED."
            )

        before = _snapshot(incident)
        uid = _parse_int_id(actor.get("sub"))
        now = utc_now()

        if payload.confirmed_severity:
            incident.severity = payload.confirmed_severity
        if payload.reason:
            incident.verification_reason = payload.reason.strip()
        incident.verified_by_user_id = uid
        incident.verified_at = now
        incident.status = "VERIFIED"
        incident.updated_at = now

        db.add(
            IncidentEvent(
                incident_id=incident.id,
                actor_user_id=uid,
                actor_role=actor.get("role"),
                from_status=before["status"],
                to_status="VERIFIED",
                note=incident.verification_reason or "Verified by administrator; awaiting dispatch approval.",
            )
        )
        AuditService.record(
            db,
            action="INCIDENT_VERIFIED",
            entity_type="incident",
            entity_id=incident.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(incident),
            reason=incident.verification_reason,
            commit=False,
        )
        cls._notify_citizen(
            db,
            incident=incident,
            notif_type="INCIDENT_VERIFIED",
            message=f"Your incident report {incident.reference_code} has been verified by operations control.",
        )
        db.commit()

        refreshed = cls.get_incident_by_id(db, incident.id)
        serialized = cls.serialize_incident(db, refreshed)
        ws_manager.broadcast_sync("INCIDENT_UPDATED", serialized.model_dump())
        return refreshed

    @classmethod
    def admin_reject(
        cls,
        db: Session,
        *,
        incident_id: int,
        payload: IncidentRejectRequest,
        actor: dict,
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        if incident.status not in {"PENDING_VERIFICATION", "MORE_INFO_REQUESTED", "VERIFIED"}:
            raise IncidentConflictError(
                f"Cannot reject incident in status '{incident.status}'."
            )

        before = _snapshot(incident)
        uid = _parse_int_id(actor.get("sub"))
        now = utc_now()

        incident.verification_reason = payload.reason
        incident.verified_by_user_id = uid
        incident.verified_at = now
        incident.resolved_at = now
        incident.status = "REJECTED"
        incident.updated_at = now

        if incident.ml_accident_id is not None:
            acc = db.query(Accident).filter(Accident.id == incident.ml_accident_id).first()
            if acc and acc.validation_status == "PENDING":
                acc.validation_status = "REJECTED"
                acc.validation_notes = payload.reason

        db.add(
            IncidentEvent(
                incident_id=incident.id,
                actor_user_id=uid,
                actor_role=actor.get("role"),
                from_status=before["status"],
                to_status="REJECTED",
                note=payload.reason,
            )
        )
        AuditService.record(
            db,
            action="INCIDENT_REJECTED",
            entity_type="incident",
            entity_id=incident.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(incident),
            reason=payload.reason,
            commit=False,
        )
        cls._notify_citizen(
            db,
            incident=incident,
            notif_type="INCIDENT_REJECTED",
            message=f"Your incident report {incident.reference_code} was closed: {payload.reason}",
        )
        db.commit()

        refreshed = cls.get_incident_by_id(db, incident.id)
        serialized = cls.serialize_incident(db, refreshed)
        ws_manager.broadcast_sync("INCIDENT_UPDATED", serialized.model_dump())
        return refreshed

    @classmethod
    def admin_request_more_info(
        cls,
        db: Session,
        *,
        incident_id: int,
        payload: IncidentRequestInfoRequest,
        actor: dict,
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        if incident.status != "PENDING_VERIFICATION":
            raise IncidentConflictError(
                f"Can only request more information when incident status is PENDING_VERIFICATION (current: '{incident.status}')."
            )

        before = _snapshot(incident)
        uid = _parse_int_id(actor.get("sub"))
        now = utc_now()

        incident.more_info_prompt = payload.prompt
        incident.status = "MORE_INFO_REQUESTED"
        incident.updated_at = now

        db.add(
            IncidentEvent(
                incident_id=incident.id,
                actor_user_id=uid,
                actor_role=actor.get("role"),
                from_status=before["status"],
                to_status="MORE_INFO_REQUESTED",
                note=payload.prompt,
            )
        )
        AuditService.record(
            db,
            action="INCIDENT_MORE_INFO_REQUESTED",
            entity_type="incident",
            entity_id=incident.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(incident),
            reason=payload.prompt,
            commit=False,
        )
        cls._notify_citizen(
            db,
            incident=incident,
            notif_type="INCIDENT_MORE_INFO_REQUESTED",
            message=f"Additional details requested for {incident.reference_code}: {payload.prompt}",
        )
        db.commit()

        refreshed = cls.get_incident_by_id(db, incident.id)
        serialized = cls.serialize_incident(db, refreshed)
        ws_manager.broadcast_sync("INCIDENT_UPDATED", serialized.model_dump())
        return refreshed

    @classmethod
    def admin_approve_dispatch(
        cls,
        db: Session,
        *,
        incident_id: int,
        payload: IncidentDispatchApproveRequest,
        actor: dict,
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        if incident.status != "VERIFIED":
            raise IncidentConflictError(
                f"Dispatch approval requires status 'VERIFIED' (current: '{incident.status}')."
            )
        emergency = None
        if incident.emergency_id is not None:
            existing_em = db.query(Emergency).filter(Emergency.id == incident.emergency_id).first()
            if (
                existing_em is None
                or existing_em.status != "PENDING"
                or existing_em.assigned_ambulance_id is not None
            ):
                raise IncidentConflictError("An operational emergency is already linked to this incident.")
            emergency = existing_em

        before = _snapshot(incident)
        uid = _parse_int_id(actor.get("sub"))
        now = utc_now()

        if emergency is None and incident.ml_accident_id is not None:
            acc = db.query(Accident).filter(Accident.id == incident.ml_accident_id).first()
            if acc:
                acc.validation_status = "VALIDATED"
                if payload.reason:
                    acc.validation_notes = payload.reason
                emergency = db.query(Emergency).filter(Emergency.accident_id == acc.id).first()

        if emergency is None:
            emergency = Emergency(
                accident_id=incident.ml_accident_id,
                status="PENDING",
            )
            db.add(emergency)
            db.flush()

        incident.emergency_id = emergency.id
        incident.dispatch_approved_by_user_id = uid
        incident.dispatch_approved_at = now
        incident.status = "DISPATCH_APPROVED"
        incident.updated_at = now

        note = (payload.reason or "").strip() or "Administrator approved emergency dispatch queue entry."
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                actor_user_id=uid,
                actor_role=actor.get("role"),
                from_status=before["status"],
                to_status="DISPATCH_APPROVED",
                note=note,
            )
        )
        AuditService.record(
            db,
            action="INCIDENT_DISPATCH_APPROVED",
            entity_type="incident",
            entity_id=incident.id,
            actor=actor,
            before_state=before,
            after_state=_snapshot(incident),
            reason=note,
            commit=False,
        )
        cls._notify_citizen(
            db,
            incident=incident,
            notif_type="INCIDENT_DISPATCH_APPROVED",
            message=f"Dispatch approved for incident {incident.reference_code}. Emergency team coordination is underway.",
            emergency_id=emergency.id,
        )
        db.commit()

        refreshed = cls.get_incident_by_id(db, incident.id)
        serialized = cls.serialize_incident(db, refreshed)
        ws_manager.broadcast_sync("INCIDENT_DISPATCH_APPROVED", serialized.model_dump())
        return refreshed

    @classmethod
    def attach_ml_advisory_to_incident(
        cls,
        db: Session,
        *,
        incident_id: int,
        sensor_dict: Dict[str, Any],
        actor: dict,
        ml_svc: MLService = ml_service,
    ) -> Incident:
        incident = cls.get_incident_by_id(db, incident_id)
        if incident.ml_accident_id is not None:
            raise IncidentConflictError("An ML advisory record is already linked to this incident.")

        prediction = ml_svc.predict(sensor_dict)
        accident = Accident(
            latitude=incident.latitude,
            longitude=incident.longitude,
            timestamp=incident.incident_timestamp,
            sensor_data=sensor_dict,
            vehicle_size=sensor_dict.get("vehiclesize", "car"),
            gyro_is_hd=bool(sensor_dict.get("gyro_is_hd", False)),
            accident_prediction=prediction["accident_detected"],
            accident_probability=prediction["accident_probability"],
            model_threshold=prediction["threshold"],
            validation_status="PENDING" if prediction["accident_detected"] else "NORMAL",
        )
        db.add(accident)
        db.flush()

        uid = _parse_int_id(actor.get("sub"))
        incident.ml_accident_id = accident.id
        incident.updated_at = utc_now()
        # Note: status intentionally preserved — ML is strictly advisory.
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                actor_user_id=uid,
                actor_role=actor.get("role"),
                from_status=incident.status,
                to_status=incident.status,
                note=(
                    f"Advisory ML telemetry score: {prediction['accident_probability']:.3f} "
                    f"(detected={prediction['accident_detected']}). Human verification remains required."
                ),
            )
        )
        AuditService.record(
            db,
            action="INCIDENT_ML_ADVISORY_EVALUATED",
            entity_type="incident",
            entity_id=incident.id,
            actor=actor,
            after_state={
                "ml_accident_id": accident.id,
                "accident_prediction": accident.accident_prediction,
                "accident_probability": accident.accident_probability,
                "status": incident.status,
            },
            commit=False,
        )
        db.commit()
        return cls.get_incident_by_id(db, incident.id)

    @staticmethod
    def _notify_citizen(
        db: Session,
        *,
        incident: Incident,
        notif_type: str,
        message: str,
        emergency_id: Optional[int] = None,
    ) -> None:
        if incident.reporter_user_id is None:
            return
        user = db.query(User).filter(User.id == incident.reporter_user_id).first()
        recipient = user.email if user else f"citizen:{incident.reporter_user_id}"
        is_sim = incident.source in {"ACCIDENT_SIMULATOR", "SIMULATED"}
        NotificationService.record_notification(
            db=db,
            recipient=recipient,
            notification_type=notif_type,
            message=message,
            emergency_id=emergency_id or incident.emergency_id,
            hospital_id=None,
            allow_external=not is_sim,
        )
