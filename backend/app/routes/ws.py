import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Query, Response, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, ConfigDict

from app.database.connection import SessionLocal, get_db
from app.models.user import User
from app.routes.auth import decode_access_token, require_authenticated_user
from app.services.rate_limiter import rate_limit_dependency
from app.services.websocket_manager import ws_manager
from app.services.ws_ticket_service import WSTicketService

logger = logging.getLogger("sern.routes.ws")

router = APIRouter(tags=["Real-Time WebSockets"])


class WSTicketRequest(BaseModel):
    """Strict empty payload rejecting any client-supplied identity or role overrides."""

    model_config = ConfigDict(extra="forbid")


def _resolve_ws_user_snapshot(websocket: WebSocket, claims: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Verify live active user status and authoritative DB role/bindings when sub maps to a DB user."""
    sub = claims.get("sub")
    if sub is None:
        return dict(claims)
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        return dict(claims)

    overrides = getattr(getattr(websocket, "app", None), "dependency_overrides", None) or {}
    override = overrides.get(get_db)
    if override is not None:
        gen = override()
        db = next(gen)
        cleanup = lambda: next(gen, None)
    else:
        db = SessionLocal()
        cleanup = db.close

    try:
        user_row = db.query(User).filter(User.id == user_id).first()
        if user_row is None:
            return dict(claims)
        if not user_row.is_active:
            return None
        refreshed = dict(claims)
        refreshed.update(
            {
                "role": user_row.role,
                "email": user_row.email,
                "name": user_row.name,
                "credential_id": user_row.credential_id,
                "ambulance_id": user_row.ambulance_id,
                "hospital_id": user_row.hospital_id,
            }
        )
        return refreshed
    finally:
        try:
            cleanup()
        except Exception:
            pass


def _extract_ws_bearer_header(websocket: WebSocket) -> Optional[str]:
    """Extract bearer token strictly from HTTP Authorization header (never URL query strings)."""
    auth_header = websocket.headers.get("authorization")
    if auth_header:
        parts = auth_header.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1]
    return None


@router.post("/ws/ticket", status_code=status.HTTP_201_CREATED)
def issue_websocket_ticket(
    response: Response,
    _payload: Optional[WSTicketRequest] = Body(default=None),
    _auth: dict = Depends(require_authenticated_user),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="ws_ticket",
            limit_attr="RATE_LIMIT_WS_TICKET_MAX",
            window_attr="RATE_LIMIT_WS_TICKET_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Issue a cryptographically random, short-lived, single-use WebSocket ticket
    strictly bound to the server-verified authenticated user session.
    """
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    ticket, ttl_seconds = WSTicketService.issue_ticket(_auth)
    return {
        "ticket": ticket,
        "expires_in_seconds": ttl_seconds,
        "connect_url": "/api/ws",
    }


@router.get("/ws")
def websocket_http_probe():
    """
    HTTP probe for the WebSocket channel. Prevents HTTP 400 Bad Request
    when proxies or health monitors ping the /ws endpoint using HTTP GET.
    """
    return {
        "status": "online",
        "channel": "Real-Time Emergency Stream",
        "protocol": "websocket",
        "auth_required": True,
        "auth_methods": ["single_use_ticket", "bearer_header"],
        "active_connections": len(ws_manager.active_connections),
        "connect_url": "/api/ws",
    }


@router.websocket("/ws")
@router.websocket("/ws/")
async def websocket_emergency_feed(websocket: WebSocket, ticket: Optional[str] = Query(None)):
    """
    Authenticated real-time push channel accepting ONLY:
    - A single-use short-lived ticket via ?ticket=... (for browser WebSocket clients)
    - Or an Authorization: Bearer <jwt> header (for non-browser API clients).
    Long-lived JWT query-string authentication (?token=...) is permanently retired.
    """
    if "token" in websocket.query_params:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Query-string JWT authentication is retired; use a single-use ticket.",
        )
        return

    header_token = _extract_ws_bearer_header(websocket)
    claims: Optional[Dict[str, Any]] = None

    if ticket is not None:
        claims = WSTicketService.consume_ticket(ticket)
        if not claims:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Invalid, expired, or already used WebSocket ticket.",
            )
            return

        # Cross-user binding check: if Authorization header also accompanies ticket, identities must match
        if header_token:
            header_claims = decode_access_token(header_token)
            if (
                not header_claims
                or str(header_claims.get("sub")) != str(claims.get("sub"))
                or header_claims.get("role") != claims.get("role")
            ):
                await websocket.close(
                    code=status.WS_1008_POLICY_VIOLATION,
                    reason="WebSocket ticket does not match authenticated user.",
                )
                return
    elif header_token:
        claims = decode_access_token(header_token)
        if not claims:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Authentication required",
            )
            return
    else:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Authentication required",
        )
        return

    resolved_claims = _resolve_ws_user_snapshot(websocket, claims)
    if resolved_claims is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Account inactive")
        return

    await ws_manager.connect(websocket, user=resolved_claims)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text('{"type": "pong"}')
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception as exc:
        logger.warning("WebSocket connection closed unexpectedly: %s", type(exc).__name__)
        ws_manager.disconnect(websocket)
