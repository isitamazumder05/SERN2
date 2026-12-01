from datetime import timedelta
import hashlib
import logging
import secrets
import smtplib
from email.message import EmailMessage
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.models.hospital import Hospital
from app.models.hospital_staff_invitation import HospitalStaffInvitation
from app.models.user import User
from app.schemas.hospital_staff import (
    BoundStaffSummary,
    DirectHospitalStaffCreateResponse,
    HospitalStaffDirectoryListResponse,
    HospitalStaffDirectoryRow,
    HospitalStaffMemberResponse,
    HospitalStaffOverviewResponse,
    HospitalStaffOverviewSummary,
    StaffAccountStatusResponse,
    StaffActivationResultResponse,
    StaffInvitationResponse,
    StaffInvitationValidationResponse,
    StaffPasswordResetResponse,
)
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.utils.datetime_utils import utc_now
from app.utils.passwords import hash_password

logger = logging.getLogger("sern.hospital_staff_invitations")


class InvitationNotFoundError(ValueError):
    pass


class InvitationConflictError(ValueError):
    pass


class InvitationGoneError(ValueError):
    pass


class InvitationPermissionError(PermissionError):
    pass


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _parse_int(val) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


class StaffInvitationService:
    """Secure administrator-driven onboarding & single-use activation for Hospital Staff."""

    @staticmethod
    def is_smtp_configured() -> bool:
        return bool((settings.SMTP_USER or "").strip() and (settings.SMTP_PASSWORD or "").strip())

    @classmethod
    def _send_smtp_invitation(cls, *, to_email: str, staff_name: str, hospital_name: str, activation_url: str) -> bool:
        if not cls.is_smtp_configured():
            return False
        sender = (settings.SMTP_FROM_EMAIL or settings.SMTP_USER or "").strip()
        msg = EmailMessage()
        msg["Subject"] = f"SERN Hospital Staff Onboarding — {hospital_name}"
        msg["From"] = sender
        msg["To"] = to_email
        msg.set_content(
            f"Hello {staff_name},\n\n"
            f"You have been invited to activate a Hospital Staff account for {hospital_name}.\n"
            f"Open this single-use activation link to set your password:\n{activation_url}\n"
        )
        try:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=8) as server:
                server.starttls()
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.send_message(msg)
            return True
        except Exception as exc:
            logger.warning("SMTP invitation delivery failed for %s: %s", to_email, exc)
            return False

    @staticmethod
    def _refresh_expiry(db: Session, inv: HospitalStaffInvitation) -> None:
        if inv.status == "PENDING" and inv.expires_at <= utc_now():
            inv.status = "EXPIRED"
            inv.updated_at = utc_now()
            db.flush()

    @classmethod
    def _serialize_invitation(
        cls,
        inv: HospitalStaffInvitation,
        hosp: Optional[Hospital],
        *,
        one_time_url: Optional[str] = None,
    ) -> StaffInvitationResponse:
        return StaffInvitationResponse(
            id=inv.id,
            hospital_id=inv.hospital_id,
            hospital_code=hosp.hospital_code if hosp else None,
            hospital_name=hosp.name if hosp else f"Hospital #{inv.hospital_id}",
            staff_name=inv.staff_name,
            staff_email=inv.staff_email,
            status=inv.status,
            delivery_mode=inv.delivery_mode,
            requires_manual_delivery=inv.delivery_mode != "SMTP_EMAIL",
            expires_at=inv.expires_at,
            activated_user_id=inv.activated_user_id,
            activated_at=inv.activated_at,
            revoked_at=inv.revoked_at,
            revoke_reason=inv.revoke_reason,
            created_at=inv.created_at,
            one_time_activation_url=one_time_url,
        )

    @classmethod
    def create_invitation(
        cls,
        db: Session,
        *,
        hospital_id: int,
        staff_name: str,
        staff_email: str,
        expires_in_hours: Optional[int],
        actor: dict,
    ) -> StaffInvitationResponse:
        hosp = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not hosp:
            raise InvitationNotFoundError(f"Hospital #{hospital_id} not found.")
        if hosp.approval_status != "APPROVED" or not hosp.is_active:
            raise InvitationConflictError(
                f"Hospital '{hosp.hospital_code or hosp.name}' must be APPROVED and active before inviting staff."
            )

        clean_email = staff_email.strip().lower()
        existing_user = db.query(User).filter(User.email == clean_email).first()
        if existing_user:
            raise InvitationConflictError(
                f"An account with email '{clean_email}' already exists."
            )

        existing_pending = (
            db.query(HospitalStaffInvitation)
            .filter(
                HospitalStaffInvitation.staff_email == clean_email,
                HospitalStaffInvitation.status == "PENDING",
            )
            .all()
        )
        for pending in existing_pending:
            cls._refresh_expiry(db, pending)
            if pending.status == "PENDING":
                raise InvitationConflictError(
                    f"An active pending invitation already exists for '{clean_email}'. Revoke or reissue it instead."
                )

        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_token(raw_token)
        ttl_hours = expires_in_hours or settings.STAFF_INVITE_EXPIRE_HOURS
        now = utc_now()
        expires_at = now + timedelta(hours=ttl_hours)

        activation_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/activate-staff?token={raw_token}"
        smtp_sent = cls._send_smtp_invitation(
            to_email=clean_email,
            staff_name=staff_name.strip(),
            hospital_name=hosp.name,
            activation_url=activation_url,
        )
        delivery_mode = "SMTP_EMAIL" if smtp_sent else "MANUAL_DEV_LINK"

        uid = _parse_int(actor.get("sub"))
        inv = HospitalStaffInvitation(
            hospital_id=hosp.id,
            staff_name=staff_name.strip(),
            staff_email=clean_email,
            token_hash=token_hash,
            status="PENDING",
            expires_at=expires_at,
            delivery_mode=delivery_mode,
            created_by_user_id=uid,
            created_at=now,
            updated_at=now,
        )
        db.add(inv)
        db.flush()

        AuditService.record(
            db,
            action="HOSPITAL_STAFF_INVITATION_CREATED",
            entity_type="hospital_staff_invitation",
            entity_id=inv.id,
            actor=actor,
            after_state={
                "hospital_id": hosp.id,
                "hospital_code": hosp.hospital_code,
                "staff_email": clean_email,
                "status": "PENDING",
                "delivery_mode": delivery_mode,
                "expires_at": expires_at.isoformat(),
            },
            commit=False,
        )
        db.commit()
        db.refresh(inv)

        exposed_url = (
            activation_url
            if (not smtp_sent and settings.APP_ENV.lower() != "production")
            else None
        )
        return cls._serialize_invitation(inv, hosp, one_time_url=exposed_url)

    @classmethod
    def revoke_invitation(
        cls,
        db: Session,
        *,
        invitation_id: int,
        reason: Optional[str],
        actor: dict,
    ) -> StaffInvitationResponse:
        inv = db.query(HospitalStaffInvitation).filter(HospitalStaffInvitation.id == invitation_id).first()
        if not inv:
            raise InvitationNotFoundError(f"Invitation #{invitation_id} not found.")
        cls._refresh_expiry(db, inv)
        if inv.status == "ACTIVATED":
            raise InvitationConflictError("Cannot revoke an invitation that has already been activated.")
        if inv.status == "REVOKED":
            raise InvitationConflictError("Invitation is already revoked.")

        now = utc_now()
        prev_status = inv.status
        inv.status = "REVOKED"
        inv.revoked_by_user_id = _parse_int(actor.get("sub"))
        inv.revoked_at = now
        inv.revoke_reason = (reason or "").strip() or "Revoked by Administrator."
        inv.updated_at = now

        hosp = db.query(Hospital).filter(Hospital.id == inv.hospital_id).first()
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_INVITATION_REVOKED",
            entity_type="hospital_staff_invitation",
            entity_id=inv.id,
            actor=actor,
            before_state={"status": prev_status},
            after_state={"status": "REVOKED", "hospital_id": inv.hospital_id},
            reason=inv.revoke_reason,
            commit=False,
        )
        db.commit()
        db.refresh(inv)
        return cls._serialize_invitation(inv, hosp)

    @classmethod
    def reissue_invitation(
        cls,
        db: Session,
        *,
        invitation_id: int,
        actor: dict,
    ) -> StaffInvitationResponse:
        old_inv = db.query(HospitalStaffInvitation).filter(HospitalStaffInvitation.id == invitation_id).first()
        if not old_inv:
            raise InvitationNotFoundError(f"Invitation #{invitation_id} not found.")
        cls._refresh_expiry(db, old_inv)
        if old_inv.status == "ACTIVATED":
            raise InvitationConflictError("Cannot reissue an already activated invitation.")

        if old_inv.status == "PENDING":
            old_inv.status = "REVOKED"
            old_inv.revoked_by_user_id = _parse_int(actor.get("sub"))
            old_inv.revoked_at = utc_now()
            old_inv.revoke_reason = "Superseded by reissued invitation."
            db.flush()

        new_resp = cls.create_invitation(
            db,
            hospital_id=old_inv.hospital_id,
            staff_name=old_inv.staff_name,
            staff_email=old_inv.staff_email,
            expires_in_hours=None,
            actor=actor,
        )
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_INVITATION_REISSUED",
            entity_type="hospital_staff_invitation",
            entity_id=new_resp.id,
            actor=actor,
            before_state={"previous_invitation_id": old_inv.id},
            after_state={"new_invitation_id": new_resp.id, "hospital_id": old_inv.hospital_id},
            commit=True,
        )
        return new_resp

    @classmethod
    def _resolve_valid_invitation(cls, db: Session, raw_token: str) -> Tuple[HospitalStaffInvitation, Hospital]:
        clean = (raw_token or "").strip()
        if len(clean) < 16:
            raise ValueError("Invalid or malformed activation token.")

        inv = (
            db.query(HospitalStaffInvitation)
            .filter(HospitalStaffInvitation.token_hash == _hash_token(clean))
            .first()
        )
        if not inv:
            raise InvitationNotFoundError("Activation token is invalid or unrecognized.")

        cls._refresh_expiry(db, inv)
        if inv.status == "REVOKED":
            db.commit()
            raise InvitationGoneError("This invitation has been revoked by an Administrator.")
        if inv.status == "EXPIRED":
            db.commit()
            raise InvitationGoneError("This invitation has expired. Ask an Administrator to reissue it.")
        if inv.status == "ACTIVATED":
            raise InvitationConflictError("This activation token has already been used.")
        if inv.status != "PENDING":
            raise InvitationConflictError(f"Invitation cannot be activated (status: {inv.status}).")

        hosp = db.query(Hospital).filter(Hospital.id == inv.hospital_id).first()
        if not hosp or hosp.approval_status != "APPROVED" or not hosp.is_active:
            raise InvitationConflictError("Target hospital is not approved and active.")
        return inv, hosp

    @classmethod
    def validate_token(cls, db: Session, raw_token: str) -> StaffInvitationValidationResponse:
        inv, hosp = cls._resolve_valid_invitation(db, raw_token)
        return StaffInvitationValidationResponse(
            valid=True,
            staff_name=inv.staff_name,
            staff_email=inv.staff_email,
            hospital_id=hosp.id,
            hospital_code=hosp.hospital_code,
            hospital_name=hosp.name,
            expires_at=inv.expires_at,
        )

    @classmethod
    def activate_invitation(cls, db: Session, *, raw_token: str, password: str) -> StaffActivationResultResponse:
        inv, hosp = cls._resolve_valid_invitation(db, raw_token)

        existing_user = db.query(User).filter(User.email == inv.staff_email).first()
        if existing_user:
            raise InvitationConflictError("An account with this email is already registered.")

        now = utc_now()
        user = User(
            name=inv.staff_name,
            email=inv.staff_email,
            password_hash=hash_password(password),
            role="Hospital Staff",
            credential_id=hosp.hospital_code,
            is_active=True,
            hospital_id=hosp.id,
            ambulance_id=None,
        )
        db.add(user)
        db.flush()

        if hosp.registered_by_user_id is None:
            hosp.registered_by_user_id = user.id

        inv.status = "ACTIVATED"
        inv.activated_user_id = user.id
        inv.activated_at = now
        inv.updated_at = now

        actor = {"sub": str(user.id), "email": user.email, "role": "Hospital Staff"}
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_ACCOUNT_ACTIVATED",
            entity_type="hospital_staff_invitation",
            entity_id=inv.id,
            actor=actor,
            before_state={"status": "PENDING"},
            after_state={"status": "ACTIVATED", "user_id": user.id, "hospital_id": hosp.id},
            commit=False,
        )
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_BINDING_ESTABLISHED",
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            after_state={"user_id": user.id, "hospital_code": hosp.hospital_code},
            commit=False,
        )
        NotificationService.record_notification(
            db=db,
            recipient="Administrator",
            hospital_id=hosp.id,
            notification_type="HOSPITAL_STAFF_ACTIVATED",
            message=f"Hospital Staff account {user.email} activated and bound to {hosp.hospital_code or hosp.name}.",
            allow_external=False,
        )
        db.commit()
        db.refresh(user)

        return StaffActivationResultResponse(
            success=True,
            message=f"Account activated for {hosp.name}. You may now sign in via Staff Login.",
            user_id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            hospital_id=hosp.id,
            hospital_code=hosp.hospital_code,
            hospital_name=hosp.name,
        )

    @classmethod
    def list_invitations(cls, db: Session) -> List[StaffInvitationResponse]:
        invs = db.query(HospitalStaffInvitation).order_by(HospitalStaffInvitation.created_at.desc(), HospitalStaffInvitation.id.desc()).all()
        changed = False
        for inv in invs:
            prev = inv.status
            cls._refresh_expiry(db, inv)
            if inv.status != prev:
                changed = True
        if changed:
            db.commit()

        hosps = {h.id: h for h in db.query(Hospital).all()}
        return [cls._serialize_invitation(inv, hosps.get(inv.hospital_id)) for inv in invs]

    @classmethod
    def get_invitation(cls, db: Session, invitation_id: int) -> StaffInvitationResponse:
        inv = db.query(HospitalStaffInvitation).filter(HospitalStaffInvitation.id == invitation_id).first()
        if not inv:
            raise InvitationNotFoundError(f"Invitation #{invitation_id} not found.")
        prev = inv.status
        cls._refresh_expiry(db, inv)
        if inv.status != prev:
            db.commit()
        hosp = db.query(Hospital).filter(Hospital.id == inv.hospital_id).first()
        return cls._serialize_invitation(inv, hosp)

    @classmethod
    def get_overview(cls, db: Session) -> HospitalStaffOverviewResponse:
        invitations = cls.list_invitations(db)
        approved_hosps = (
            db.query(Hospital)
            .filter(Hospital.approval_status == "APPROVED", Hospital.is_active.is_(True))
            .order_by(Hospital.id.asc())
            .all()
        )
        staff_users = db.query(User).filter(User.role == "Hospital Staff").order_by(User.id.asc()).all()

        hosp_rows: List[HospitalStaffDirectoryRow] = []
        with_staff = 0
        without_staff = 0
        for h in approved_hosps:
            bound = [
                u
                for u in staff_users
                if (u.hospital_id == h.id)
                or (h.registered_by_user_id == u.id)
                or (h.hospital_code and (u.credential_id or "").strip() == h.hospital_code and u.hospital_id is None)
            ]
            if bound:
                with_staff += 1
            else:
                without_staff += 1
            hosp_rows.append(
                HospitalStaffDirectoryRow(
                    hospital_id=h.id,
                    hospital_code=h.hospital_code,
                    hospital_name=h.name,
                    approval_status=h.approval_status,
                    is_active=h.is_active,
                    assigned_staff_count=len(bound),
                    assigned_staff=[
                        BoundStaffSummary(
                            id=u.id,
                            name=u.name,
                            email=u.email,
                            credential_id=u.credential_id,
                            is_active=u.is_active,
                        )
                        for u in bound
                    ],
                )
            )

        summary = HospitalStaffOverviewSummary(
            total_approved_hospitals=len(approved_hosps),
            hospitals_with_staff=with_staff,
            hospitals_without_staff=without_staff,
            pending_invitations=sum(1 for i in invitations if i.status == "PENDING"),
            activated_staff_accounts=len(staff_users),
            expired_or_revoked_invitations=sum(1 for i in invitations if i.status in {"EXPIRED", "REVOKED"}),
        )
        return HospitalStaffOverviewResponse(
            smtp_configured=cls.is_smtp_configured(),
            summary=summary,
            hospitals=hosp_rows,
            invitations=invitations,
        )

    @classmethod
    def provision_direct_staff(
        cls,
        db: Session,
        *,
        hospital_id: int,
        staff_name: str,
        staff_email: str,
        password: str,
        actor: dict,
    ) -> DirectHospitalStaffCreateResponse:
        """
        Directly provision and activate a Hospital Staff account in development/demo mode.
        Fails closed in production when DEMO_STAFF_LOGIN_ENABLED is not True.
        """
        if settings.APP_ENV.lower() != "development" and settings.DEMO_STAFF_LOGIN_ENABLED is not True:
            raise InvitationPermissionError(
                "Direct hospital staff provisioning is disabled outside local development/demo mode."
            )

        hosp = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not hosp:
            raise InvitationNotFoundError(f"Hospital #{hospital_id} not found.")
        if hosp.approval_status != "APPROVED" or not hosp.is_active:
            raise InvitationConflictError(
                f"Hospital '{hosp.hospital_code or hosp.name}' must be APPROVED and active before provisioning staff."
            )

        clean_email = staff_email.strip().lower()
        if db.query(User).filter(User.email == clean_email).first():
            raise InvitationConflictError(f"An account with email '{clean_email}' already exists.")

        existing_bound = (
            db.query(User)
            .filter(User.role == "Hospital Staff", User.hospital_id == hosp.id, User.is_active.is_(True))
            .first()
        )
        if existing_bound or hosp.registered_by_user_id is not None:
            raise InvitationConflictError(
                f"Hospital '{hosp.hospital_code or hosp.name}' already has an assigned staff account."
            )

        user = User(
            name=staff_name.strip(),
            email=clean_email,
            password_hash=hash_password(password),
            role="Hospital Staff",
            credential_id=hosp.hospital_code,
            is_active=True,
            hospital_id=hosp.id,
            ambulance_id=None,
        )
        db.add(user)
        db.flush()

        hosp.registered_by_user_id = user.id

        AuditService.record(
            db,
            action="HOSPITAL_STAFF_DIRECT_PROVISIONED",
            entity_type="user",
            entity_id=user.id,
            actor=actor,
            after_state={
                "email": user.email,
                "role": user.role,
                "hospital_id": hosp.id,
                "hospital_code": hosp.hospital_code,
                "is_active": True,
            },
            commit=False,
        )
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_BINDING_ESTABLISHED",
            entity_type="hospital",
            entity_id=hosp.id,
            actor=actor,
            after_state={"user_id": user.id, "hospital_code": hosp.hospital_code},
            commit=False,
        )
        db.commit()
        db.refresh(user)

        return DirectHospitalStaffCreateResponse(
            success=True,
            message=f"Hospital Staff account created for {hosp.name} ({hosp.hospital_code}).",
            user_id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            hospital_id=hosp.id,
            hospital_code=hosp.hospital_code,
            hospital_name=hosp.name,
            is_active=user.is_active,
        )

    @staticmethod
    def list_hospital_staff_accounts(
        db: Session,
        *,
        search: Optional[str] = None,
        hospital_id: Optional[int] = None,
        is_active: Optional[bool] = None,
    ) -> HospitalStaffDirectoryListResponse:
        from sqlalchemy import or_

        query = db.query(User).filter(User.role == "Hospital Staff")
        if hospital_id is not None:
            query = query.filter(User.hospital_id == hospital_id)
        if is_active is not None:
            query = query.filter(User.is_active.is_(is_active))
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.filter(or_(User.name.ilike(term), User.email.ilike(term)))

        users = query.order_by(User.id.asc()).all()
        hosps = {h.id: h for h in db.query(Hospital).all()}
        items = []
        for u in users:
            hosp = hosps.get(u.hospital_id) if u.hospital_id is not None else None
            items.append(
                HospitalStaffMemberResponse(
                    id=u.id,
                    name=u.name,
                    email=u.email,
                    role=u.role,
                    hospital_id=u.hospital_id,
                    hospital_code=hosp.hospital_code if hosp else u.credential_id,
                    hospital_name=hosp.name if hosp else None,
                    credential_id=u.credential_id,
                    is_active=u.is_active,
                    created_at=u.created_at,
                    updated_at=u.updated_at,
                )
            )
        return HospitalStaffDirectoryListResponse(items=items, total=len(items))

    @staticmethod
    def reset_hospital_staff_password(
        db: Session,
        *,
        user_id: int,
        new_password: Optional[str],
        generate_temporary: bool,
        reason: Optional[str],
        actor: dict,
    ) -> StaffPasswordResetResponse:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise InvitationNotFoundError(f"Staff user #{user_id} not found.")
        if user.role != "Hospital Staff":
            raise InvitationPermissionError(
                f"User #{user_id} holds role '{user.role}'. Only Hospital Staff accounts may be managed here."
            )

        temp_pw: Optional[str] = None
        if generate_temporary:
            temp_pw = f"{secrets.token_urlsafe(10)}A1!"
            raw_pw = temp_pw
        else:
            if not new_password:
                raise ValueError("Provide a new password or set generate_temporary=True.")
            raw_pw = new_password

        user.password_hash = hash_password(raw_pw)
        user.token_version = (user.token_version or 0) + 1
        user.updated_at = utc_now()

        clean_reason = (reason or "").strip() or "Temporary password reset by Administrator."
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_PASSWORD_RESET",
            entity_type="user",
            entity_id=user.id,
            actor=actor,
            after_state={
                "email": user.email,
                "hospital_id": user.hospital_id,
                "sessions_revoked": True,
            },
            reason=clean_reason,
            commit=False,
        )
        db.commit()
        db.refresh(user)

        return StaffPasswordResetResponse(
            success=True,
            message=f"Password reset for {user.email}. Active sessions have been revoked.",
            user_id=user.id,
            email=user.email,
            sessions_revoked=True,
            temporary_password=temp_pw,
        )

    @staticmethod
    def set_hospital_staff_status(
        db: Session,
        *,
        user_id: int,
        is_active: bool,
        reason: Optional[str],
        actor: dict,
    ) -> StaffAccountStatusResponse:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise InvitationNotFoundError(f"Staff user #{user_id} not found.")
        if user.role != "Hospital Staff":
            raise InvitationPermissionError(
                f"User #{user_id} holds role '{user.role}'. Only Hospital Staff accounts may be managed here."
            )
        if user.is_active == is_active:
            raise InvitationConflictError(
                f"Staff account '{user.email}' is already {'active' if is_active else 'deactivated'}."
            )

        if is_active:
            if user.hospital_id is None:
                raise InvitationConflictError("Cannot reactivate a Hospital Staff account with no hospital binding.")
            hosp = db.query(Hospital).filter(Hospital.id == user.hospital_id).first()
            if not hosp or hosp.approval_status != "APPROVED" or not hosp.is_active:
                raise InvitationConflictError(
                    "Cannot reactivate staff account because its assigned hospital is not approved and active."
                )

        prev_active = user.is_active
        user.is_active = is_active
        sessions_revoked = False
        if not is_active:
            user.token_version = (user.token_version or 0) + 1
            sessions_revoked = True
        user.updated_at = utc_now()

        clean_reason = (reason or "").strip() or (
            "Reactivated by Administrator." if is_active else "Deactivated by Administrator."
        )
        AuditService.record(
            db,
            action="HOSPITAL_STAFF_REACTIVATED" if is_active else "HOSPITAL_STAFF_DEACTIVATED",
            entity_type="user",
            entity_id=user.id,
            actor=actor,
            before_state={"is_active": prev_active, "hospital_id": user.hospital_id},
            after_state={"is_active": is_active, "hospital_id": user.hospital_id, "sessions_revoked": sessions_revoked},
            reason=clean_reason,
            commit=False,
        )
        db.commit()
        db.refresh(user)

        return StaffAccountStatusResponse(
            success=True,
            message=f"Staff account {user.email} {'reactivated' if is_active else 'deactivated'}.",
            user_id=user.id,
            email=user.email,
            is_active=user.is_active,
            hospital_id=user.hospital_id,
            sessions_revoked=sessions_revoked,
        )
