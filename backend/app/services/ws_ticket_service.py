import copy
import hashlib
import json
import logging
import secrets
import threading
import time
from typing import Any, Dict, Optional, Tuple

from app.config import settings

logger = logging.getLogger("sern.ws_ticket")

MAX_ACTIVE_WS_TICKETS = 4096


class WSTicketService:
    """
    Issues and atomically validates short-lived, cryptographically random,
    single-use WebSocket authentication tickets bound to the authenticated session.
    """

    _lock = threading.Lock()
    _tickets: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def clear_all(cls) -> None:
        with cls._lock:
            cls._tickets.clear()

    @staticmethod
    def _hash_ticket(raw_ticket: str) -> str:
        return hashlib.sha256(raw_ticket.encode("utf-8")).hexdigest()

    @classmethod
    def issue_ticket(
        cls,
        actor: Dict[str, Any],
        *,
        ttl_seconds: Optional[int] = None,
    ) -> Tuple[str, int]:
        """Issue a single-use opaque ticket strictly from server-verified actor claims."""
        effective_ttl = max(5, min(int(ttl_seconds or settings.WS_TICKET_TTL_SECONDS), 120))
        claims = {
            "sub": str(actor.get("sub")) if actor.get("sub") is not None else None,
            "email": actor.get("email"),
            "role": actor.get("role"),
            "name": actor.get("name"),
            "credential_id": actor.get("credential_id"),
            "ambulance_id": actor.get("ambulance_id"),
            "hospital_id": actor.get("hospital_id"),
        }
        raw_ticket = secrets.token_urlsafe(32)
        digest = cls._hash_ticket(raw_ticket)

        backend_mode = (settings.RATE_LIMIT_BACKEND or "database").strip().lower()
        if backend_mode == "redis" and settings.RATE_LIMIT_REDIS_URL:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(settings.RATE_LIMIT_REDIS_URL, decode_responses=True)
                client.setex(f"ws_ticket:{digest}", effective_ttl, json.dumps(claims))
                return raw_ticket, effective_ttl
            except Exception as exc:
                logger.warning("Redis WS ticket store unavailable (%s); falling back to process store.", exc)

        now = time.monotonic()
        with cls._lock:
            if len(cls._tickets) >= MAX_ACTIVE_WS_TICKETS:
                expired = [k for k, v in cls._tickets.items() if now > v["expires_at"]]
                for k in expired:
                    cls._tickets.pop(k, None)
            cls._tickets[digest] = {
                "claims": claims,
                "expires_at": now + effective_ttl,
            }
        return raw_ticket, effective_ttl

    @classmethod
    def consume_ticket(cls, raw_ticket: Optional[str]) -> Optional[Dict[str, Any]]:
        """
        Validate and atomically burn a single-use ticket.
        Rejects missing, malformed, JWT-shaped, expired, or replayed tickets.
        """
        if not isinstance(raw_ticket, str):
            return None
        candidate = raw_ticket.strip()
        if not candidate or len(candidate) < 20 or len(candidate) > 256 or "." in candidate:
            return None

        digest = cls._hash_ticket(candidate)

        backend_mode = (settings.RATE_LIMIT_BACKEND or "database").strip().lower()
        if backend_mode == "redis" and settings.RATE_LIMIT_REDIS_URL:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(settings.RATE_LIMIT_REDIS_URL, decode_responses=True)
                raw_payload = client.getdel(f"ws_ticket:{digest}")
                if raw_payload is not None:
                    return json.loads(raw_payload)
            except Exception as exc:
                logger.debug("Redis WS ticket consume fallback: %s", exc)

        with cls._lock:
            record = cls._tickets.pop(digest, None)
        if not record:
            return None
        if time.monotonic() > record["expires_at"]:
            return None
        return copy.deepcopy(record["claims"])
