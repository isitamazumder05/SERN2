from typing import List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models.ambulance import Ambulance
from app.models.hospital import Hospital
from app.models.resource_request_event import ResourceRequestEvent
from app.models.user import User
from app.schemas.ambulance import V1AmbulanceApprovalRequest
from app.schemas.hospital import V1HospitalApprovalRequest
from app.schemas.resource_request import (
    ResourceMoreInfoResponsePayload,
    ResourceRequestDetailResponse,
    ResourceRequestEventResponse,
    ResourceRequestReviewPayload,
    ResourceRequestSummaryResponse,
    StaffCandidateResponse,
)
from app.services.audit_service import AuditService
from app.services.fleet_service import (
    FleetConflictError,
    FleetNotFoundError,
    FleetPermissionError,
    FleetService,
)
from app.services.hospital_service import (
    HospitalConflictError,
    HospitalNotFoundError,
    HospitalPermissionError,
    HospitalService,
)
from app.services.notification_service import NotificationService
from app.services.websocket_manager import ws_manager
from app.utils.datetime_utils import utc_now


class ResourceRequestService:
    """Unified coordination layer for Ambulance & Hospital onboarding requests."""

    @staticmethod
    def _serialize_ambulance_request(db: Session, amb: Ambulance) -> ResourceRequestSummaryResponse:
        sub_user = (
            db.query(User).filter(User.id == amb.registered_by_user_id).first()
            if amb.registered_by_user_id is not None
            else None
        )
        return ResourceRequestSummaryResponse(
            resource_type="AMBULANCE",
            resource_id=amb.id,
            code=amb.ambulance_code or amb.registration_number,
            title=f"{amb.ambulance_code or 'UNIT'} ({amb.registration_number})",
            approval_status=amb.approval_status,
            approval_notes=amb.approval_notes,
            is_active=amb.is_active,
            operational_status=amb.status,
            submitted_by_user_id=amb.registered_by_user_id,
            submitted_by_email=sub_user.email if sub_user else None,
            contact_details=amb.contact_details,
            representative_name=sub_user.name if sub_user else None,
            supporting_info=amb.supporting_info,
            latitude=amb.latitude,
            longitude=amb.longitude,
            details={
                "registration_number": amb.registration_number,
                "ambulance_code": amb.ambulance_code,
                "vehicle_type": amb.vehicle_type,
                "base_location": amb.base_location,
                "assigned_staff_user_id": amb.assigned_staff_user_id,
                "last_location_at": amb.last_location_at.isoformat() if amb.last_location_at else None,
            },
            created_at=amb.created_at,
        )

    @staticmethod
    def _serialize_hospital_request(db: Session, hosp: Hospital) -> ResourceRequestSummaryResponse:
        sub_user = (
            db.query(User).filter(User.id == hosp.registered_by_user_id).first()
            if hosp.registered_by_user_id is not None
            else None
        )
        return ResourceRequestSummaryResponse(
            resource_type="HOSPITAL",
            resource_id=hosp.id,
            code=hosp.hospital_code,
            title=hosp.name,
            approval_status=hosp.approval_status,
            approval_notes=hosp.approval_notes,
            is_active=hosp.is_active,
            operational_status=hosp.availability_status,
            submitted_by_user_id=hosp.registered_by_user_id,
            submitted_by_email=sub_user.email if sub_user else None,
            contact_details=hosp.contact_information,
            representative_name=hosp.representative_name,
            supporting_info=hosp.supporting_info,
            latitude=hosp.latitude,
            longitude=hosp.longitude,
            details={
                "hospital_code": hosp.hospital_code,
                "address": hosp.address,
                "facilities": list(hosp.facilities or []),
                "general_beds_total": hosp.general_beds_total,
                "general_beds_available": hosp.general_beds_available,
                "icu_beds_total": hosp.icu_beds_total,
                "icu_beds_available": hosp.icu_beds_available,
                "trauma_capacity_total": hosp.trauma_capacity_total,
                "trauma_capacity_available": hosp.trauma_capacity_available,
                "capacity_updated_at": hosp.capacity_updated_at.isoformat() if hosp.capacity_updated_at else None,
            },
            created_at=hosp.created_at,
        )

    @classmethod
    def list_requests(
        cls,
        db: Session,
        *,
        actor: dict,
        resource_type: Optional[str] = None,
        approval_status: Optional[str] = None,
    ) -> Tuple[List[ResourceRequestSummaryResponse], int]:
        role = actor.get("role")
        clean_type = resource_type.strip().upper() if resource_type else None
        clean_status = approval_status.strip().upper() if approval_status else None
        items: List[ResourceRequestSummaryResponse] = []

        if clean_type in (None, "AMBULANCE") and role in {"Administrator", "Ambulance Staff"}:
            ambs, _ = FleetService.list_ambulances(
                db,
                actor=actor,
                approval_status=clean_status,
                limit=200,
                offset=0,
            )
            items.extend(cls._serialize_ambulance_request(db, a) for a in ambs)

        if clean_type in (None, "HOSPITAL") and role in {"Administrator", "Hospital Staff"}:
            hosps, _ = HospitalService.list_hospitals(
                db,
                actor=actor,
                approval_status=clean_status,
                limit=200,
                offset=0,
            )
            items.extend(cls._serialize_hospital_request(db, h) for h in hosps)

        items.sort(key=lambda r: r.created_at, reverse=True)
        return items, len(items)

    @classmethod
    def get_request_detail(
        cls,
        db: Session,
        *,
        resource_type: str,
        resource_id: int,
        actor: dict,
    ) -> ResourceRequestDetailResponse:
        rtype = resource_type.strip().upper()
        if rtype == "AMBULANCE":
            amb = FleetService.get_ambulance_by_id(db, resource_id)
            FleetService.assert_ambulance_access(amb, actor)
            summary = cls._serialize_ambulance_request(db, amb)
        elif rtype == "HOSPITAL":
            hosp = HospitalService.get_hospital_by_id(db, resource_id)
            HospitalService.assert_hospital_access(hosp, actor)
            summary = cls._serialize_hospital_request(db, hosp)
        else:
            raise ValueError(f"Unsupported resource_type '{resource_type}'.")

        events = (
            db.query(ResourceRequestEvent)
            .filter(
                ResourceRequestEvent.resource_type == rtype,
                ResourceRequestEvent.resource_id == resource_id,
            )
            .order_by(ResourceRequestEvent.created_at.asc(), ResourceRequestEvent.id.asc())
            .all()
        )
        return ResourceRequestDetailResponse(
            **summary.model_dump(),
            events=[ResourceRequestEventResponse.model_validate(e) for e in events],
        )

    @classmethod
    def review_request(
        cls,
        db: Session,
        *,
        resource_type: str,
        resource_id: int,
        payload: ResourceRequestReviewPayload,
        actor: dict,
    ) -> ResourceRequestDetailResponse:
        if actor.get("role") != "Administrator":
            raise FleetPermissionError("Only Administrators can review or approve resource requests.")

        rtype = resource_type.strip().upper()
        if rtype == "AMBULANCE":
            FleetService.set_approval_status(
                db,
                ambulance_id=resource_id,
                payload=V1AmbulanceApprovalRequest(
                    approval_status=payload.approval_status,
                    notes=payload.reason,
                ),
                actor=actor,
            )
        elif rtype == "HOSPITAL":
            HospitalService.set_approval_status(
                db,
                hospital_id=resource_id,
                payload=V1HospitalApprovalRequest(
                    approval_status=payload.approval_status,
                    notes=payload.reason,
                ),
                actor=actor,
            )
        else:
            raise ValueError(f"Unsupported resource_type '{resource_type}'.")

        return cls.get_request_detail(db, resource_type=rtype, resource_id=resource_id, actor=actor)

    @classmethod
    def respond_more_info(
        cls,
        db: Session,
        *,
        resource_type: str,
        resource_id: int,
        payload: ResourceMoreInfoResponsePayload,
        actor: dict,
    ) -> ResourceRequestDetailResponse:
        rtype = resource_type.strip().upper()
        uid = int(actor["sub"]) if actor.get("sub") and str(actor["sub"]).isdigit() else None
        role = actor.get("role") or "Unknown"

        if rtype == "AMBULANCE":
            amb = FleetService.get_ambulance_by_id(db, resource_id)
            FleetService.assert_ambulance_access(amb, actor)
            if amb.approval_status not in {"MORE_INFORMATION_REQUESTED", "SUBMITTED", "PENDING_REVIEW"}:
                raise FleetConflictError(
                    f"Cannot submit additional info when status is '{amb.approval_status}'."
                )
            prev = amb.approval_status
            if payload.contact_details:
                amb.contact_details = payload.contact_details.strip()
            if payload.base_location:
                amb.base_location = payload.base_location.strip()
            if payload.supporting_info:
                amb.supporting_info = payload.supporting_info.strip()
            amb.approval_status = "PENDING_REVIEW"
            amb.approval_notes = payload.response_note
            amb.last_updated = utc_now()
            code_label = amb.ambulance_code or amb.registration_number
            entity_type = "ambulance"
        elif rtype == "HOSPITAL":
            hosp = HospitalService.get_hospital_by_id(db, resource_id)
            HospitalService.assert_hospital_access(hosp, actor)
            if hosp.approval_status not in {"MORE_INFORMATION_REQUESTED", "SUBMITTED", "PENDING_REVIEW"}:
                raise HospitalConflictError(
                    f"Cannot submit additional info when status is '{hosp.approval_status}'."
                )
            prev = hosp.approval_status
            if payload.contact_details:
                hosp.contact_information = payload.contact_details.strip()
            if payload.representative_name:
                hosp.representative_name = payload.representative_name.strip()
            if payload.supporting_info:
                hosp.supporting_info = payload.supporting_info.strip()
            hosp.approval_status = "PENDING_REVIEW"
            hosp.approval_notes = payload.response_note
            code_label = hosp.hospital_code or hosp.name
            entity_type = "hospital"
        else:
            raise ValueError(f"Unsupported resource_type '{resource_type}'.")

        db.add(
            ResourceRequestEvent(
                resource_type=rtype,
                resource_id=resource_id,
                actor_user_id=uid,
                actor_role=role,
                from_status=prev,
                to_status="PENDING_REVIEW",
                note=payload.response_note,
            )
        )
        AuditService.record(
            db,
            action=f"{rtype}_MORE_INFO_SUBMITTED",
            entity_type=entity_type,
            entity_id=resource_id,
            actor=actor,
            before_state={"approval_status": prev},
            after_state={"approval_status": "PENDING_REVIEW"},
            reason=payload.response_note,
            commit=False,
        )
        NotificationService.record_notification(
            db=db,
            recipient="Administrator",
            hospital_id=resource_id if rtype == "HOSPITAL" else None,
            notification_type="RESOURCE_MORE_INFO_SUBMITTED",
            message=f"{rtype} {code_label} provided requested information: {payload.response_note}",
            allow_external=False,
        )
        db.commit()
        detail = cls.get_request_detail(db, resource_type=rtype, resource_id=resource_id, actor=actor)
        ws_manager.broadcast_sync("RESOURCE_REQUEST_UPDATED", detail.model_dump(), db=db)
        return detail

    @staticmethod
    def list_staff_candidates(db: Session, *, role_filter: Optional[str] = None) -> List[StaffCandidateResponse]:
        query = db.query(User).filter(User.role.in_(["Ambulance Staff", "Hospital Staff"]))
        if role_filter:
            query = query.filter(User.role == role_filter)
        users = query.order_by(User.id.asc()).all()
        return [
            StaffCandidateResponse(
                id=u.id,
                name=u.name,
                email=u.email,
                role=u.role,
                credential_id=u.credential_id,
                ambulance_id=u.ambulance_id,
                hospital_id=u.hospital_id,
                is_active=u.is_active,
            )
            for u in users
        ]
