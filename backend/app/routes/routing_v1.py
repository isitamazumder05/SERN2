from typing import Literal, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.routes.auth import require_roles
from app.services.osm_routing_service import OSMRoutingService
from app.services.rate_limiter import rate_limit_dependency

router = APIRouter(prefix="/routing", tags=["OSM Road Routing v1"])


class OSMRouteQueryRequest(BaseModel):
    origin_lat: float = Field(..., ge=-90.0, le=90.0)
    origin_lon: float = Field(..., ge=-180.0, le=180.0)
    dest_lat: float = Field(..., ge=-90.0, le=90.0)
    dest_lon: float = Field(..., ge=-180.0, le=180.0)
    optimization: Literal["DISTANCE", "FASTEST", "CONGESTION_AWARE"] = "DISTANCE"


class OSMRefreshRequest(BaseModel):
    south: float = Field(12.88, ge=-90.0, le=90.0)
    west: float = Field(77.52, ge=-180.0, le=180.0)
    north: float = Field(13.06, ge=-90.0, le=90.0)
    east: float = Field(77.72, ge=-180.0, le=180.0)
    timeout_seconds: float = Field(5.0, ge=1.0, le=30.0)


@router.get("/status")
def get_osm_routing_status(
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Inspect cached OpenStreetMap road-network extract freshness and coverage bounds."""
    try:
        OSMRoutingService.load_graph()
    except Exception as exc:
        return {
            **OSMRoutingService.get_cache_status(),
            "graph_error": str(exc),
        }
    return OSMRoutingService.get_cache_status()


@router.post("/route")
def compute_osm_route(
    payload: OSMRouteQueryRequest,
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """
    Calculate shortest road-network path over cached OpenStreetMap graph using Dijkstra.
    Returns explicit error_code and route_available=False if coordinates are disconnected or outside coverage
    (never falls back silently to straight-line distance).
    """
    return OSMRoutingService.calculate_route(
        payload.origin_lat,
        payload.origin_lon,
        payload.dest_lat,
        payload.dest_lon,
        optimization=payload.optimization,
        live_traffic_available=False,
    )


@router.post("/refresh-osm")
def refresh_osm_cache_status(
    payload: OSMRefreshRequest = OSMRefreshRequest(),
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="overpass_refresh",
            limit_attr="RATE_LIMIT_OVERPASS_MAX",
            window_attr="RATE_LIMIT_OVERPASS_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Attempt an optional Overpass API live OSM fetch (Administrator only).
    Fails gracefully without disrupting cached road routing when offline or rate-limited.
    """
    bbox: Tuple[float, float, float, float] = (
        payload.south,
        payload.west,
        payload.north,
        payload.east,
    )
    if bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid bounding box: south < north and west < east required.",
        )
    return OSMRoutingService.refresh_from_overpass(bbox, timeout_seconds=payload.timeout_seconds)
