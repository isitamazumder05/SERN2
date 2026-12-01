from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database.connection import get_db
from app.models.emergency import Emergency
from app.schemas.routing import RouteCreate, RouteResponse
from app.services.routing_adapter import RoutingAdapterService
from app.services.handover_service import _resolve_ambulance_scope_id, _resolve_hospital_scope_id
from app.services.websocket_manager import ws_manager
from app.routes.auth import require_roles

router = APIRouter(prefix="/routing", tags=["Routing Integration Boundary"])


def _assert_routing_emergency_access(db: Session, auth: dict, emergency_id: int) -> None:
    role = auth.get("role")
    if role == "Administrator":
        return
    em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
    if not em:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Emergency #{emergency_id} not found.",
        )
    if role == "Ambulance Staff":
        amb_id = _resolve_ambulance_scope_id(db, auth)
        if amb_id is None or em.assigned_ambulance_id != amb_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: You are not assigned to this emergency.",
            )
        return
    if role == "Hospital Staff":
        hosp_id = _resolve_hospital_scope_id(db, auth)
        if hosp_id is None or em.hospital_id != hosp_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: This emergency is not routed to your hospital.",
            )
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")


@router.post("/{emergency_id}", response_model=RouteResponse, status_code=status.HTTP_201_CREATED)
def receive_route_from_member4(
    emergency_id: int,
    payload: RouteCreate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """
    Integration endpoint for road-network routing module.
    Accepts calculated route distance, duration, and geometry for an emergency.
    """
    if payload.emergency_id != emergency_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Path emergency_id ({emergency_id}) does not match body emergency_id ({payload.emergency_id})."
        )
    _assert_routing_emergency_access(db, _auth, emergency_id)
    try:
        route = RoutingAdapterService.store_route_info(db, payload)
        resp = RouteResponse.model_validate(route)
        ws_manager.broadcast_sync("ROUTE_UPDATED", resp.model_dump(), db=db)
        return resp
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/{emergency_id}", response_model=RouteResponse)
def get_route_for_emergency(
    emergency_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve stored road-network route information for an emergency (no fabricated mock fallback)."""
    _assert_routing_emergency_access(db, _auth, emergency_id)
    route = RoutingAdapterService.get_route_info(db, emergency_id)
    if not route:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No route information found for Emergency #{emergency_id}."
        )
    return route


@router.post("/{emergency_id}/mock")
def generate_mock_route_endpoint(
    emergency_id: int,
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """Retired legacy mock route generation endpoint (M6 S-06)."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy mock route endpoint is retired. Use OpenStreetMap road routing via /api/v1/routing/route.",
    )

