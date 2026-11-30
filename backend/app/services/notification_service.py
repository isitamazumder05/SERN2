import logging
from typing import Optional, List
import urllib.parse
from sqlalchemy.orm import Session
from app.config import settings
from app.models.notification import Notification
from app.services.websocket_manager import ws_manager

logger = logging.getLogger("sern.notifications")


class NotificationService:
    """
    Live notification broadcast service for municipal-ready emergency networks.
    Features:
    - Real-time Twilio SMS dispatch to on-duty paramedics and emergency contacts.
    - Firebase Cloud Messaging (FCM) mobile push alerts to hospital trauma desks.
    - Zero-latency WebSocket broadcast to connected dispatch dashboards.
    - High-fidelity simulated fallback when live cloud credentials are omitted.
    """

    @classmethod
    def _send_twilio_sms(cls, to_number: str, body: str) -> Optional[str]:
        """Send live SMS via Twilio REST API if credentials are provided."""
        if not (settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_FROM_NUMBER):
            return None

        import urllib.request
        import base64

        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Messages.json"
        data = urllib.parse.urlencode({
            "From": settings.TWILIO_FROM_NUMBER,
            "To": to_number,
            "Body": body
        }).encode("utf-8")

        auth_str = f"{settings.TWILIO_ACCOUNT_SID}:{settings.TWILIO_AUTH_TOKEN}"
        auth_bytes = base64.b64encode(auth_str.encode("utf-8")).decode("ascii")

        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Authorization", f"Basic {auth_bytes}")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")

        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                if response.status in (200, 201):
                    logger.info("[TWILIO SMS] Delivered to %s: %s", to_number, body[:40])
                    return "SENT_TWILIO_SMS"
        except Exception as exc:
            logger.warning("[TWILIO SMS FAILED] Recipient %s: %s", to_number, exc)
            return "TWILIO_ERROR_FALLBACK"

        return None

    @classmethod
    def _send_fcm_push(cls, recipient: str, title: str, body: str, data: dict = None) -> Optional[str]:
        """Send live mobile push notification via Firebase Cloud Messaging (FCM) if configured."""
        if not settings.FCM_SERVER_KEY:
            return None

        import urllib.request
        import json

        url = "https://fcm.googleapis.com/fcm/send"
        payload = {
            "to": recipient if recipient.startswith("/") or len(recipient) > 30 else "/topics/emergency",
            "notification": {
                "title": title,
                "body": body,
                "sound": "emergency_siren.wav",
                "priority": "high"
            },
            "data": data or {}
        }

        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST")
        req.add_header("Authorization", f"key={settings.FCM_SERVER_KEY}")
        req.add_header("Content-Type", "application/json")

        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                if response.status == 200:
                    logger.info("[FCM PUSH] Delivered to %s", recipient)
                    return "SENT_FCM_PUSH"
        except Exception as exc:
            logger.warning("[FCM PUSH FAILED] %s", exc)
            return "FCM_ERROR_FALLBACK"

        return None

    @classmethod
    def record_notification(
        cls,
        db: Session,
        recipient: str,
        notification_type: str,
        message: str,
        emergency_id: Optional[int] = None,
        hospital_id: Optional[int] = None,
        allow_external: bool = True,
    ) -> Notification:
        # Check for live Twilio SMS or FCM delivery (strictly disabled for simulated/non-operational events)
        delivery_status = "SIMULATED_DELIVERED" if allow_external else "SIMULATED_ISOLATED"
        is_simulated = True

        if allow_external and notification_type in ("SMS", "DISPATCH_ALERT") and settings.TWILIO_ACCOUNT_SID:
            twilio_res = cls._send_twilio_sms(recipient, message)
            if twilio_res == "SENT_TWILIO_SMS":
                delivery_status = "SENT_TWILIO_SMS"
                is_simulated = False

        if allow_external and notification_type in ("FCM", "PUSH", "HOSPITAL_ALERT") and settings.FCM_SERVER_KEY:
            fcm_res = cls._send_fcm_push(recipient, f"SERN Emergency #{emergency_id or 'ALERT'}", message)
            if fcm_res == "SENT_FCM_PUSH":
                delivery_status = "SENT_FCM_PUSH"
                is_simulated = False

        notification = Notification(
            emergency_id=emergency_id,
            hospital_id=hospital_id,
            recipient=recipient,
            notification_type=notification_type,
            message=message,
            delivery_status=delivery_status,
            is_simulated=is_simulated
        )
        db.add(notification)
        db.flush()  # assign notification.id

        logger.info(
            "[%s] Type: %s | Recipient: %s | Emergency: %s | Msg: %s",
            delivery_status, notification_type, recipient, emergency_id, message
        )

        # Broadcast notification strictly to authorized WebSocket subscribers
        try:
            ws_manager.broadcast_sync("NOTIFICATION_RECORDED", {
                "id": notification.id,
                "emergency_id": emergency_id,
                "hospital_id": hospital_id,
                "recipient": recipient,
                "notification_type": notification_type,
                "message": message,
                "delivery_status": delivery_status,
                "is_simulated": is_simulated,
                "created_at": notification.timestamp.isoformat() if notification.timestamp else None
            }, db=db)
        except Exception as exc:
            logger.debug("WebSocket broadcast skipped: %s", exc)

        return notification

    @staticmethod
    def get_notifications_for_emergency(db: Session, emergency_id: int) -> List[Notification]:
        return db.query(Notification).filter(Notification.emergency_id == emergency_id).all()

    @staticmethod
    def build_scoped_query(db: Session, actor: dict):
        """
        Return (query, is_allowed) strictly filtered to the caller's role & resource ownership.
        Shared across both /api/notifications and /api/v1/notifications.
        """
        from sqlalchemy import or_
        from app.models.emergency import Emergency
        from app.models.hospital import Hospital
        from app.models.incident import Incident
        from app.models.user import User
        from app.services.handover_service import _resolve_ambulance_scope_id, _resolve_hospital_scope_id

        role = actor.get("role")
        query = db.query(Notification)

        if role == "Administrator":
            return query, True

        if role == "Public Citizen":
            try:
                uid = int(actor.get("sub"))
            except (TypeError, ValueError):
                uid = None
            user_email = (actor.get("email") or "").strip()
            if uid is not None and not user_email:
                u = db.query(User).filter(User.id == uid).first()
                if u:
                    user_email = u.email
            owned_em_ids = (
                [
                    row[0]
                    for row in db.query(Incident.emergency_id)
                    .filter(Incident.reporter_user_id == uid, Incident.emergency_id.isnot(None))
                    .all()
                ]
                if uid is not None
                else []
            )
            conditions = []
            if user_email:
                conditions.append(Notification.recipient == user_email)
            if owned_em_ids:
                conditions.append(Notification.emergency_id.in_(owned_em_ids))
            if not conditions:
                return None, False
            return query.filter(or_(*conditions)), True

        if role == "Ambulance Staff":
            amb_id = _resolve_ambulance_scope_id(db, actor)
            user_email = (actor.get("email") or "").strip()
            owned_em_ids = (
                [row[0] for row in db.query(Emergency.id).filter(Emergency.assigned_ambulance_id == amb_id).all()]
                if amb_id is not None
                else []
            )
            conditions = []
            if user_email:
                conditions.append(Notification.recipient == user_email)
            if owned_em_ids:
                conditions.append(Notification.emergency_id.in_(owned_em_ids))
            if not conditions:
                return None, False
            return query.filter(or_(*conditions)), True

        if role == "Hospital Staff":
            hosp_id = _resolve_hospital_scope_id(db, actor)
            user_email = (actor.get("email") or "").strip()
            conditions = []
            if user_email:
                conditions.append(Notification.recipient == user_email)
            if hosp_id is not None:
                conditions.append(Notification.hospital_id == hosp_id)
                hosp = db.query(Hospital).filter(Hospital.id == hosp_id).first()
                if hosp:
                    conditions.append(Notification.recipient == hosp.name)
            if not conditions:
                return None, False
            return query.filter(or_(*conditions)), True

        return None, False
