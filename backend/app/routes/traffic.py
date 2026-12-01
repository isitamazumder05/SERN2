from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database.connection import get_db
from app.models.emergency import Emergency
from app.models.accident import Accident
from app.models.ambulance import Ambulance
from app.models.incident import Incident
from app.services.traffic_service import TrafficService
from app.services.routing_adapter import RoutingAdapterService
from app.services.handover_service import _resolve_ambulance_scope_id
from app.schemas.routing import RouteCreate, RouteResponse
from app.services.websocket_manager import ws_manager
from app.services.audit_service import AuditService
from app.routes.auth import require_roles

router = APIRouter(prefix="/traffic", tags=["Traffic & Smart Signal Prioritization"])


class PreemptionRequest(BaseModel):
    intersection_id: Optional[str] = None
    emergency_id: Optional[int] = None
    action: str = Field(default="TOGGLE", description="TOGGLE, ACTIVATE, CLEAR")


class CongestionUpdateRequest(BaseModel):
    intersection_id: str
    congestion_index: int = Field(..., ge=0, le=100)
    recalculate_active_routes: bool = True


class TelemetrySignalEvaluation(BaseModel):
    current_latitude: float
    current_longitude: float
    speed_kmh: float = Field(default=45.0, ge=0.0)


@router.get("/intersections")
def get_intersections(
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve real-time status, signals, countdowns, and congestion for all monitored intersections."""
    return TrafficService.get_all_intersections()


@router.get("/corridors")
def get_active_corridors(
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve active emergency green corridors and prioritized signals."""
    return TrafficService.get_active_corridors()


@router.post("/preempt")
def manage_signal_preemption(
    payload: PreemptionRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Prioritize traffic signals for emergency response (Administrator only).
    Locks signal to GREEN_PREEMPTION, clearing green corridors for ambulances.
    """
    if payload.emergency_id:
        if payload.action.upper() == "CLEAR":
            TrafficService.clear_green_corridor(payload.emergency_id)
            AuditService.record(
                db,
                action="GREEN_CORRIDOR_CLEARED",
                entity_type="emergency",
                entity_id=payload.emergency_id,
                actor=_auth,
                commit=True,
            )
            return {"status": "cleared", "emergency_id": payload.emergency_id}
        else:
            intersections = TrafficService.get_all_intersections()
            int_ids = [item["id"] for item in intersections[:4]]
            corridor = TrafficService.activate_green_corridor_for_emergency(payload.emergency_id, int_ids)
            AuditService.record(
                db,
                action="GREEN_CORRIDOR_ACTIVATED",
                entity_type="emergency",
                entity_id=payload.emergency_id,
                actor=_auth,
                after_state={"intersections": int_ids},
                commit=True,
            )
            return corridor
    elif payload.intersection_id:
        try:
            node = TrafficService.toggle_signal_preemption(payload.intersection_id)
            AuditService.record(
                db,
                action="SIGNAL_PREEMPTION_TOGGLED",
                entity_type="intersection",
                entity_id=payload.intersection_id,
                actor=_auth,
                after_state={"signal_state": node.get("signal_state")},
                commit=True,
            )
            return node
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either intersection_id or emergency_id must be provided."
        )


@router.post("/congestion")
def update_traffic_congestion(
    payload: CongestionUpdateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Simulate or update congestion levels on road network corridors (Administrator only).
    When congestion increases, automatically evaluates and re-optimizes active routes.
    """
    try:
        updated_node = TrafficService.update_congestion(payload.intersection_id, payload.congestion_index)

        recalculated_routes = []
        if payload.recalculate_active_routes:
            active_emergencies = db.query(Emergency).filter(
                Emergency.status.in_(["DISPATCHED", "ASSIGNED", "EN_ROUTE"])
            ).all()

            for em in active_emergencies:
                acc = db.query(Accident).filter(Accident.id == em.accident_id).first() if em.accident_id else None
                inc = db.query(Incident).filter(Incident.emergency_id == em.id).first()
                amb = db.query(Ambulance).filter(Ambulance.id == em.assigned_ambulance_id).first() if em.assigned_ambulance_id else None
                dest_lat = acc.latitude if acc else (inc.latitude if inc else None)
                dest_lon = acc.longitude if acc else (inc.longitude if inc else None)
                if dest_lat is not None and dest_lon is not None and amb and amb.latitude is not None and amb.longitude is not None:
                    from app.models.hospital import Hospital
                    hosp = db.query(Hospital).filter(Hospital.id == em.hospital_id).first() if em.hospital_id else None
                    calc = TrafficService.calculate_multi_route_strategies(
                        origin_lat=amb.latitude,
                        origin_lon=amb.longitude,
                        accident_lat=dest_lat,
                        accident_lon=dest_lon,
                        hospital_lat=hosp.latitude if hosp else None,
                        hospital_lon=hosp.longitude if hosp else None,
                        emergency_id=em.id,
                    )
                    route_payload = RouteCreate(
                        emergency_id=em.id,
                        distance_km=calc["distance_km"],
                        estimated_duration_minutes=calc["estimated_duration_minutes"],
                        route_geometry=calc["route_geometry"],
                        source="SERN_DYNAMIC_REROUTING_ENGINE"
                    )
                    stored = RoutingAdapterService.store_route_info(db, route_payload)
                    resp = RouteResponse.model_validate(stored)
                    ws_manager.broadcast_sync("ROUTE_UPDATED", resp.model_dump(), db=db)
                    recalculated_routes.append(resp.model_dump())

        return {
            "node": updated_node,
            "recalculated_routes_count": len(recalculated_routes),
            "recalculated_routes": recalculated_routes
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/recalculate/{emergency_id}", response_model=RouteResponse)
def recalculate_route(
    emergency_id: int,
    avoid_congestion: bool = True,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Recalculates road-network route for an active emergency (Administrator only).
    Requires verified ambulance origin and incident/accident coordinates (no fabricated fallbacks).
    """
    em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
    if not em:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Emergency #{emergency_id} not found.")

    acc = db.query(Accident).filter(Accident.id == em.accident_id).first() if em.accident_id else None
    inc = db.query(Incident).filter(Incident.emergency_id == em.id).first()
    amb = db.query(Ambulance).filter(Ambulance.id == em.assigned_ambulance_id).first() if em.assigned_ambulance_id else None
    from app.models.hospital import Hospital
    hosp = db.query(Hospital).filter(Hospital.id == em.hospital_id).first() if em.hospital_id else None

    if not amb or amb.latitude is None or amb.longitude is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot recalculate route for Emergency #{emergency_id}: no assigned ambulance with live coordinates.",
        )

    dest_lat = acc.latitude if acc else (inc.latitude if inc else None)
    dest_lon = acc.longitude if acc else (inc.longitude if inc else None)
    if dest_lat is None or dest_lon is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot recalculate route for Emergency #{emergency_id}: target coordinates unavailable.",
        )

    calc = TrafficService.calculate_multi_route_strategies(
        origin_lat=amb.latitude,
        origin_lon=amb.longitude,
        accident_lat=dest_lat,
        accident_lon=dest_lon,
        hospital_lat=hosp.latitude if hosp else None,
        hospital_lon=hosp.longitude if hosp else None,
        emergency_id=emergency_id,
    )

    route_payload = RouteCreate(
        emergency_id=emergency_id,
        distance_km=calc["distance_km"],
        estimated_duration_minutes=calc["estimated_duration_minutes"],
        route_geometry=calc["route_geometry"],
        source="SERN_OSM_ROAD_NETWORK_ROUTER"
    )
    stored = RoutingAdapterService.store_route_info(db, route_payload)
    resp = RouteResponse.model_validate(stored)
    ws_manager.broadcast_sync("ROUTE_UPDATED", resp.model_dump(), db=db)
    return resp


@router.post("/corridors/{emergency_id}/evaluate-signals")
def evaluate_predictive_signals_endpoint(
    emergency_id: int,
    payload: TelemetrySignalEvaluation,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff")),
):
    """
    Evaluates ambulance GPS progress along route and triggers predictive green corridor
    signal preemption before reaching each intersection. Enforces unit ownership for Ambulance Staff.
    """
    em = db.query(Emergency).filter(Emergency.id == emergency_id).first()
    if not em:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Emergency #{emergency_id} not found.")
    if _auth.get("role") != "Administrator":
        amb_id = _resolve_ambulance_scope_id(db, _auth)
        if amb_id is None or em.assigned_ambulance_id != amb_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: You can only evaluate corridor signals for your assigned emergency.",
            )
    return TrafficService.evaluate_predictive_signals(
        emergency_id=emergency_id,
        current_lat=payload.current_latitude,
        current_lon=payload.current_longitude,
        speed_kmh=payload.speed_kmh
    )


@router.post("/reset")
def reset_traffic_signals(
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Resets all traffic signals to standard cycle and clears all green corridors (Administrator only)."""
    TrafficService.reset_all_signals()
    AuditService.record(
        db,
        action="TRAFFIC_SIGNALS_RESET",
        entity_type="traffic",
        entity_id="global",
        actor=_auth,
        commit=True,
    )
    ws_manager.broadcast_sync("TRAFFIC_SIGNAL_UPDATED", {
        "intersections": TrafficService.get_all_intersections(),
        "status": "ALL_SIGNALS_RESET"
    }, db=db)
    return {"status": "success", "message": "All signals reset to normal cycles."}
