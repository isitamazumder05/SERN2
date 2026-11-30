import asyncio
import copy
import json
import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import WebSocket
from sqlalchemy.orm import Session

from app.database.connection import SessionLocal, get_db
from app.models.ambulance import Ambulance
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident
from app.models.user import User

logger = logging.getLogger("sern.websocket")

ACTIVE_INCOMING_EMERGENCY_STATUSES = {
    "DISPATCHED",
    "EN_ROUTE",
    "AT_SCENE",
    "TRANSPORTING",
    "AT_HOSPITAL",
}


def _parse_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _sanitize_for_recipient(event_type: str, payload: Dict[str, Any], role: str) -> Dict[str, Any]:
    """Redact reporter email/name or admin-internal route candidates for non-admin operational views."""
    if role == "Administrator":
        return payload
    cleaned = copy.deepcopy(payload)
    if event_type in {"INCIDENT_REPORTED", "INCIDENT_UPDATED", "INCIDENT_DISPATCH_APPROVED"}:
        if role != "Public Citizen":
            cleaned["reporter_email"] = None
            cleaned["reporter_name"] = None
    elif event_type == "ROUTE_UPDATED" and role == "Public Citizen":
        cleaned.pop("candidates", None)
    return cleaned


class ConnectionManager:
    """
    Manages authenticated WebSocket connections and enforces fail-closed,
    per-connection backend authorization before any event is transmitted.
    """

    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.connection_users: Dict[WebSocket, Dict[str, Any]] = {}
        self.connection_apps: Dict[WebSocket, Any] = {}
        self.connection_loops: Dict[WebSocket, asyncio.AbstractEventLoop] = {}

    async def connect(self, websocket: WebSocket, user: Optional[Dict[str, Any]] = None):
        await websocket.accept()
        self.active_connections.append(websocket)
        if user:
            self.connection_users[websocket] = dict(user)
        app = getattr(websocket, "app", None)
        if app is not None:
            self.connection_apps[websocket] = app
        try:
            self.connection_loops[websocket] = asyncio.get_running_loop()
        except RuntimeError:
            pass
        logger.info("WebSocket client connected. Active connections: %d", len(self.active_connections))
        await websocket.send_text(json.dumps({
            "type": "CONNECTION_ESTABLISHED",
            "message": "Connected to SERN Real-Time Operations Stream",
            "active_clients": len(self.active_connections),
            "role": user.get("role") if user else None,
        }))

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        self.connection_users.pop(websocket, None)
        self.connection_apps.pop(websocket, None)
        self.connection_loops.pop(websocket, None)
        logger.info("WebSocket client disconnected. Remaining connections: %d", len(self.active_connections))

    def _open_db_session(self) -> Tuple[Optional[Session], Any]:
        """Resolve an ephemeral DB session honoring any FastAPI get_db dependency overrides."""
        for app in list(self.connection_apps.values()):
            overrides = getattr(app, "dependency_overrides", None) or {}
            override = overrides.get(get_db)
            if override is not None:
                try:
                    gen = override()
                    session = next(gen)

                    def _close_override():
                        try:
                            next(gen, None)
                        except StopIteration:
                            pass
                        except Exception:
                            pass

                    return session, _close_override
                except Exception as exc:
                    logger.debug("WebSocket override DB resolution failed: %s", exc)

        session = SessionLocal()
        return session, session.close

    @staticmethod
    def _resolve_event_context(
        db: Optional[Session],
        event_type: str,
        payload: Dict[str, Any],
        scope: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        scope = scope or {}
        incident_id = _parse_int(scope.get("incident_id"))
        emergency_id = _parse_int(scope.get("emergency_id"))
        ambulance_id = _parse_int(scope.get("ambulance_id"))
        hospital_id = _parse_int(scope.get("hospital_id"))
        reporter_user_id = _parse_int(scope.get("reporter_user_id"))

        scope_amb_ids: Set[int] = {
            x for x in (_parse_int(i) for i in (scope.get("ambulance_ids") or [])) if x is not None
        }
        scope_hosp_ids: Set[int] = {
            x for x in (_parse_int(i) for i in (scope.get("hospital_ids") or [])) if x is not None
        }

        if incident_id is None:
            if event_type in {"INCIDENT_REPORTED", "INCIDENT_UPDATED", "INCIDENT_DISPATCH_APPROVED"}:
                incident_id = _parse_int(payload.get("id"))
            if incident_id is None:
                incident_id = _parse_int(payload.get("incident_id")) or _parse_int(
                    (payload.get("incident") or {}).get("id")
                    if isinstance(payload.get("incident"), dict)
                    else None
                )

        if emergency_id is None:
            emergency_id = _parse_int(payload.get("emergency_id"))
            if emergency_id is None and event_type in {"EMERGENCY_STATUS_UPDATED", "HOSPITAL_ASSIGNED"}:
                emergency_id = _parse_int(payload.get("id"))
            if emergency_id is None and isinstance(payload.get("emergency"), dict):
                emergency_id = _parse_int(payload["emergency"].get("id"))
            if emergency_id is None and isinstance(payload.get("active_corridor"), dict):
                emergency_id = _parse_int(payload["active_corridor"].get("emergency_id"))
            if emergency_id is None:
                emergency_id = _parse_int(payload.get("cleared_emergency_id"))

        if ambulance_id is None:
            if event_type in {"AMBULANCE_STATUS_UPDATED", "AMBULANCE_LOCATION_UPDATED", "AMBULANCE_TELEMETRY"}:
                ambulance_id = _parse_int(payload.get("id"))
            if ambulance_id is None:
                ambulance_id = _parse_int(payload.get("ambulance_id")) or _parse_int(payload.get("assigned_ambulance_id"))
            if ambulance_id is None and isinstance(payload.get("assigned_ambulance"), dict):
                ambulance_id = _parse_int(payload["assigned_ambulance"].get("id"))
            if ambulance_id is None and isinstance(payload.get("ambulance"), dict):
                ambulance_id = _parse_int(payload["ambulance"].get("id"))
            if ambulance_id is None and isinstance(payload.get("emergency"), dict):
                ambulance_id = _parse_int(payload["emergency"].get("assigned_ambulance_id"))

        if hospital_id is None:
            if event_type == "HOSPITAL_CAPACITY_UPDATED":
                hospital_id = _parse_int(payload.get("id"))
            if hospital_id is None:
                hospital_id = _parse_int(payload.get("hospital_id"))
            if hospital_id is None and isinstance(payload.get("hospital"), dict):
                hospital_id = _parse_int(payload["hospital"].get("id"))
            if hospital_id is None and isinstance(payload.get("emergency"), dict):
                hospital_id = _parse_int(payload["emergency"].get("hospital_id"))

        if reporter_user_id is None:
            reporter_user_id = _parse_int(payload.get("reporter_user_id"))

        if db is not None:
            if incident_id is not None and (emergency_id is None or reporter_user_id is None):
                inc = db.query(Incident).filter(Incident.id == incident_id).first()
                if inc is not None:
                    if reporter_user_id is None:
                        reporter_user_id = inc.reporter_user_id
                    if emergency_id is None:
                        emergency_id = inc.emergency_id

            if emergency_id is not None:
                em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
                if em is not None:
                    if ambulance_id is None:
                        ambulance_id = em.assigned_ambulance_id
                    if hospital_id is None:
                        hospital_id = em.hospital_id
                if reporter_user_id is None:
                    inc = db.query(Incident).filter(Incident.emergency_id == emergency_id).first()
                    if inc is not None:
                        reporter_user_id = inc.reporter_user_id

        if ambulance_id is not None:
            scope_amb_ids.add(ambulance_id)
        if hospital_id is not None:
            scope_hosp_ids.add(hospital_id)

        return {
            "incident_id": incident_id,
            "emergency_id": emergency_id,
            "ambulance_id": ambulance_id,
            "hospital_id": hospital_id,
            "ambulance_ids": scope_amb_ids,
            "hospital_ids": scope_hosp_ids,
            "reporter_user_id": reporter_user_id,
            "recipient": (payload.get("recipient") or "").strip().lower(),
        }

    @staticmethod
    def _resolve_connection_principal(
        db: Optional[Session],
        claims: Optional[Dict[str, Any]],
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Revalidate user active state and load authoritative unit/hospital bindings."""
        if not claims:
            return False, None

        uid = _parse_int(claims.get("sub"))
        role = claims.get("role")
        email = (claims.get("email") or "").strip().lower()
        bound_amb_id = _parse_int(claims.get("ambulance_id"))
        bound_hosp_id = _parse_int(claims.get("hospital_id"))
        cred_id = (claims.get("credential_id") or "").strip()

        if db is not None and uid is not None:
            db_user = db.query(User).filter(User.id == uid).first()
            if db_user is not None:
                if not db_user.is_active:
                    return False, None
                if claims.get("tv", 0) != (db_user.token_version or 0):
                    return False, None
                role = db_user.role
                email = (db_user.email or "").strip().lower()
                bound_amb_id = db_user.ambulance_id
                bound_hosp_id = db_user.hospital_id
                cred_id = (db_user.credential_id or "").strip()

        if role not in {"Administrator", "Public Citizen", "Ambulance Staff", "Hospital Staff"}:
            return False, None

        amb_ids: Set[int] = set()
        amb_recipient_labels: Set[str] = set()
        if role == "Ambulance Staff":
            if bound_amb_id is not None:
                amb_ids.add(bound_amb_id)
            if db is not None:
                if uid is not None:
                    for a in db.query(Ambulance).filter(Ambulance.assigned_staff_user_id == uid).all():
                        amb_ids.add(a.id)
                if cred_id:
                    for a in db.query(Ambulance).filter(
                        (Ambulance.registration_number == cred_id) | (Ambulance.ambulance_code == cred_id)
                    ).all():
                        amb_ids.add(a.id)
                if amb_ids:
                    for a in db.query(Ambulance).filter(Ambulance.id.in_(amb_ids)).all():
                        if a.registration_number:
                            amb_recipient_labels.add(f"ambulance {a.registration_number.lower()}")
                        if a.ambulance_code:
                            amb_recipient_labels.add(f"ambulance {a.ambulance_code.lower()}")

        hosp_id: Optional[int] = bound_hosp_id
        hosp_name: Optional[str] = None
        if role == "Hospital Staff" and db is not None:
            if hosp_id is None and cred_id:
                h = db.query(Hospital).filter(Hospital.hospital_code == cred_id).first()
                if h is not None:
                    hosp_id = h.id
                    hosp_name = h.name
            elif hosp_id is not None:
                h = db.query(Hospital).filter(Hospital.id == hosp_id).first()
                if h is not None:
                    hosp_name = h.name

        return True, {
            "uid": uid,
            "role": role,
            "email": email,
            "amb_ids": amb_ids,
            "amb_recipient_labels": amb_recipient_labels,
            "hosp_id": hosp_id,
            "hosp_name": hosp_name.lower() if hosp_name else None,
        }

    @staticmethod
    def _is_authorized(
        db: Optional[Session],
        principal: Dict[str, Any],
        event_type: str,
        ctx: Dict[str, Any],
    ) -> bool:
        role = principal["role"]
        if role == "Administrator":
            return True

        # Admin-only events
        if event_type in {"ACCIDENT_REGISTERED", "ACCIDENT_VALIDATED", "DASHBOARD_RESET", "TRAFFIC_CONGESTION_UPDATED"}:
            return False

        uid = principal["uid"]
        email = principal["email"]
        amb_ids: Set[int] = principal["amb_ids"]
        hosp_id: Optional[int] = principal["hosp_id"]

        if event_type in {"INCIDENT_REPORTED", "INCIDENT_UPDATED", "INCIDENT_DISPATCH_APPROVED"}:
            if role == "Public Citizen":
                return uid is not None and ctx["reporter_user_id"] == uid
            if role == "Ambulance Staff":
                return bool(amb_ids & ctx["ambulance_ids"])
            if role == "Hospital Staff":
                return hosp_id is not None and hosp_id in ctx["hospital_ids"]
            return False

        if event_type == "NOTIFICATION_RECORDED":
            recipient = ctx["recipient"]
            if role == "Public Citizen":
                return (bool(email) and recipient == email) or (uid is not None and ctx["reporter_user_id"] == uid)
            if role == "Ambulance Staff":
                return (
                    (bool(email) and recipient == email)
                    or (recipient in principal["amb_recipient_labels"])
                    or bool(amb_ids & ctx["ambulance_ids"])
                )
            if role == "Hospital Staff":
                return (hosp_id is not None and hosp_id in ctx["hospital_ids"]) or (
                    bool(principal["hosp_name"]) and recipient == principal["hosp_name"]
                )
            return False

        if event_type in {"AMBULANCE_STATUS_UPDATED", "AMBULANCE_LOCATION_UPDATED", "AMBULANCE_TELEMETRY"}:
            if role == "Ambulance Staff":
                return bool(amb_ids & ctx["ambulance_ids"])
            target_amb = ctx["ambulance_id"]
            if db is None or target_amb is None:
                return False
            if role == "Hospital Staff":
                if hosp_id is None:
                    return False
                incoming = (
                    db.query(Emergency)
                    .filter(
                        Emergency.assigned_ambulance_id == target_amb,
                        Emergency.hospital_id == hosp_id,
                        Emergency.status.in_(ACTIVE_INCOMING_EMERGENCY_STATUSES),
                    )
                    .first()
                )
                return incoming is not None
            if role == "Public Citizen":
                if uid is None:
                    return False
                citizen_active = (
                    db.query(Emergency)
                    .join(Incident, Incident.emergency_id == Emergency.id)
                    .filter(
                        Incident.reporter_user_id == uid,
                        Emergency.assigned_ambulance_id == target_amb,
                        Emergency.status.notin_(["COMPLETED", "CANCELLED"]),
                    )
                    .first()
                )
                return citizen_active is not None
            return False

        if event_type == "HOSPITAL_CAPACITY_UPDATED":
            if role == "Hospital Staff":
                return hosp_id is not None and hosp_id in ctx["hospital_ids"]
            return False

        if event_type in {"HOSPITAL_DIRECTORY_UPDATED", "FLEET_DIRECTORY_UPDATED"}:
            return role in {"Hospital Staff", "Ambulance Staff"}

        if event_type in {
            "AMBULANCE_DISPATCHED",
            "EMERGENCY_STATUS_UPDATED",
            "HOSPITAL_ASSIGNED",
            "HOSPITAL_ACCEPTANCE_UPDATED",
            "PATIENT_HANDOVER_CONFIRMED",
            "ROUTE_UPDATED",
        }:
            if role == "Ambulance Staff":
                return bool(amb_ids & ctx["ambulance_ids"])
            if role == "Hospital Staff":
                return hosp_id is not None and hosp_id in ctx["hospital_ids"]
            if role == "Public Citizen":
                return uid is not None and ctx["reporter_user_id"] == uid
            return False

        if event_type == "TRAFFIC_SIGNAL_UPDATED":
            if role == "Ambulance Staff":
                return ctx["emergency_id"] is not None and bool(amb_ids & ctx["ambulance_ids"])
            return False

        # Fail closed on any unrecognized event type
        return False

    def _prepare_deliveries(
        self,
        event_type: str,
        payload: Dict[str, Any],
        *,
        db: Optional[Session] = None,
        scope: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[WebSocket, str], List[WebSocket]]:
        deliveries: Dict[WebSocket, str] = {}
        to_disconnect: List[WebSocket] = []
        cleanup_fn = None

        if db is None:
            db, cleanup_fn = self._open_db_session()

        try:
            ctx = self._resolve_event_context(db, event_type, payload, scope)
            for conn in list(self.active_connections):
                claims = self.connection_users.get(conn)
                is_active_valid, principal = self._resolve_connection_principal(db, claims)
                if not is_active_valid or principal is None:
                    to_disconnect.append(conn)
                    continue
                if self._is_authorized(db, principal, event_type, ctx):
                    filtered_payload = _sanitize_for_recipient(event_type, payload, principal["role"])
                    deliveries[conn] = json.dumps(
                        {"type": event_type, "data": filtered_payload},
                        default=str,
                    )
        finally:
            if cleanup_fn is not None:
                try:
                    cleanup_fn()
                except Exception:
                    pass

        return deliveries, to_disconnect

    async def _deliver_one(self, connection: WebSocket, message_str: str) -> bool:
        try:
            await connection.send_text(message_str)
            return True
        except Exception as exc:
            logger.warning("Failed to deliver WebSocket message to client: %s", exc)
            return False

    async def _close_unauthorized(self, connection: WebSocket) -> None:
        self.disconnect(connection)
        try:
            await connection.close(code=1008, reason="Account inactive or unauthorized")
        except Exception:
            pass

    async def _deliver(
        self,
        deliveries: Dict[WebSocket, str],
        to_disconnect: List[WebSocket],
    ) -> None:
        for dead_or_inactive in to_disconnect:
            await self._close_unauthorized(dead_or_inactive)

        disconnected = []
        for connection, message_str in deliveries.items():
            ok = await self._deliver_one(connection, message_str)
            if not ok:
                disconnected.append(connection)

        for dead_conn in disconnected:
            self.disconnect(dead_conn)

    async def broadcast(
        self,
        event_type: str,
        payload: Dict[str, Any],
        *,
        db: Optional[Session] = None,
        scope: Optional[Dict[str, Any]] = None,
    ):
        """Send an authorization-filtered event payload strictly to eligible connections."""
        if not self.active_connections:
            return
        deliveries, to_disconnect = self._prepare_deliveries(event_type, payload, db=db, scope=scope)
        await self._deliver(deliveries, to_disconnect)

    def broadcast_sync(
        self,
        event_type: str,
        payload: Dict[str, Any],
        *,
        db: Optional[Session] = None,
        scope: Optional[Dict[str, Any]] = None,
    ):
        """Synchronous wrapper for thread-safe, authorization-filtered event delivery."""
        if not self.active_connections:
            return

        deliveries, to_disconnect = self._prepare_deliveries(event_type, payload, db=db, scope=scope)
        if not deliveries and not to_disconnect:
            return

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        remaining_deliveries: Dict[WebSocket, str] = {}
        remaining_disconnects: List[WebSocket] = []

        for dead_conn in to_disconnect:
            target_loop = self.connection_loops.get(dead_conn)
            if running_loop is not None and running_loop is target_loop:
                running_loop.create_task(self._close_unauthorized(dead_conn))
            elif target_loop is not None and target_loop.is_running():
                try:
                    asyncio.run_coroutine_threadsafe(self._close_unauthorized(dead_conn), target_loop).result(timeout=2.0)
                except Exception:
                    self.disconnect(dead_conn)
            else:
                remaining_disconnects.append(dead_conn)

        for conn, message_str in deliveries.items():
            target_loop = self.connection_loops.get(conn)
            if running_loop is not None and (target_loop is None or running_loop is target_loop):
                running_loop.create_task(self._deliver_one(conn, message_str))
            elif target_loop is not None and target_loop.is_running():
                try:
                    ok = asyncio.run_coroutine_threadsafe(self._deliver_one(conn, message_str), target_loop).result(timeout=2.0)
                    if not ok:
                        self.disconnect(conn)
                except Exception as exc:
                    logger.debug("Cross-loop WebSocket send skipped: %s", exc)
                    self.disconnect(conn)
            else:
                remaining_deliveries[conn] = message_str

        if remaining_deliveries or remaining_disconnects:
            try:
                asyncio.run(self._deliver(remaining_deliveries, remaining_disconnects))
            except Exception as exc:
                logger.debug("broadcast_sync skipped: %s", exc)


ws_manager = ConnectionManager()
