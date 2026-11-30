from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.ambulance import Ambulance
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident
from app.models.route import RouteInfo
from app.routes.auth import require_roles
from app.services.assignment_service import (
    AssignmentConflictError,
    AssignmentNotFoundError,
    AssignmentPermissionError,
    AssignmentService,
)
from app.services.audit_service import AuditService
from app.services.handover_service import HandoverService
from app.services.osm_routing_service import OSMRoutingService
from app.services.recommendation_service import RecommendationService
from app.utils.datetime_utils import utc_now

router = APIRouter(prefix="/dispatch", tags=["Dispatch Simulator & Approval v1"])


class DispatchSimulateRequest(BaseModel):
    incident_id: int = Field(..., ge=1)
    required_facility: Optional[str] = Field(None, max_length=60)
    optimization: Literal["DISTANCE", "FASTEST", "CONGESTION_AWARE"] = "DISTANCE"


class DispatchApproveRequest(BaseModel):
    incident_id: int = Field(..., ge=1)
    ambulance_id: int = Field(..., ge=1)
    hospital_id: Optional[int] = Field(None, ge=1)
    optimization: Literal["DISTANCE", "FASTEST", "CONGESTION_AWARE"] = "DISTANCE"
    notes: Optional[str] = Field(None, max_length=500)


@router.post("/simulate")
def simulate_dispatch(
    payload: DispatchSimulateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Read-only dispatch simulator (Administrator only).
    Evaluates eligible/excluded ambulances and hospitals using OSM road-network Dijkstra routing.
    Does NOT mutate any database rows, statuses, assignments, notifications, or audit logs.
    """
    incident = db.query(Incident).filter(Incident.id == payload.incident_id).first()
    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident #{payload.incident_id} not found.",
        )

    rec = RecommendationService.recommend_for_incident(
        db,
        incident=incident,
        required_facility=payload.required_facility,
        optimization=payload.optimization,
    )
    return {
        "simulated": True,
        "non_mutating": True,
        "incident": {
            "id": incident.id,
            "reference_code": incident.reference_code,
            "status": incident.status,
            "severity": incident.severity,
            "category": incident.category,
            "latitude": incident.latitude,
            "longitude": incident.longitude,
            "address_label": incident.address_label,
        },
        **rec,
    }


@router.post("/approve", status_code=status.HTTP_201_CREATED)
def approve_and_execute_dispatch(
    payload: DispatchApproveRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Explicit Administrator dispatch execution for a DISPATCH_APPROVED incident.
    Revalidates ambulance/hospital eligibility, verifies OSM road-network route availability,
    performs atomic assignment via AssignmentService, persists OSM RouteInfo, and logs audit history.
    """
    incident = db.query(Incident).filter(Incident.id == payload.incident_id).first()
    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident #{payload.incident_id} not found.",
        )

    if incident.status != "DISPATCH_APPROVED" or incident.emergency_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Incident #{incident.id} must be in status 'DISPATCH_APPROVED' before dispatch execution "
                f"(current status: '{incident.status}')."
            ),
        )

    ambulance = db.query(Ambulance).filter(Ambulance.id == payload.ambulance_id).first()
    if not ambulance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ambulance #{payload.ambulance_id} not found.",
        )

    hospital: Optional[Hospital] = None
    if payload.hospital_id is not None:
        hospital = db.query(Hospital).filter(Hospital.id == payload.hospital_id).first()
        if not hospital:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Hospital #{payload.hospital_id} not found.",
            )

    # Validate OSM road-network route availability BEFORE committing any assignment mutations.
    if hospital is not None:
        osm_route = OSMRoutingService.calculate_mission_route(
            ambulance_lat=ambulance.latitude,
            ambulance_lon=ambulance.longitude,
            incident_lat=incident.latitude,
            incident_lon=incident.longitude,
            hospital_lat=hospital.latitude,
            hospital_lon=hospital.longitude,
            optimization=payload.optimization,
        )
        if not osm_route["route_available"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"OSM road route unavailable ({osm_route.get('error_code')}): {osm_route.get('reason')}"
                ),
            )
        persist_dist_km = osm_route["total_distance_km"]
        persist_duration_min = osm_route["total_estimated_duration_minutes"]
        persist_geom = {
            "type": "LineString",
            "coordinates": osm_route["route_geometry"]["coordinates"],
            "leaflet_latlngs": osm_route["leaflet_latlngs"],
            "leg_to_scene": osm_route["leg_to_scene"],
            "leg_to_hospital": osm_route["leg_to_hospital"],
            "eta_is_estimate": osm_route["eta_is_estimate"],
            "eta_label": osm_route["eta_label"],
            "attribution": osm_route["attribution"],
        }
    else:
        osm_route = OSMRoutingService.calculate_route(
            ambulance.latitude,
            ambulance.longitude,
            incident.latitude,
            incident.longitude,
            optimization=payload.optimization,
        )
        if not osm_route["route_available"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"OSM road route unavailable ({osm_route.get('error_code')}): {osm_route.get('reason')}"
                ),
            )
        persist_dist_km = osm_route["distance_km"]
        persist_duration_min = osm_route["estimated_duration_minutes"]
        persist_geom = {
            "type": "LineString",
            "coordinates": osm_route["route_geometry"]["coordinates"],
            "leaflet_latlngs": osm_route["leaflet_latlngs"],
            "leg_to_scene": osm_route,
            "leg_to_hospital": None,
            "eta_is_estimate": osm_route["eta_is_estimate"],
            "eta_label": osm_route["eta_label"],
            "attribution": osm_route["attribution"],
        }

    try:
        assignment_result = AssignmentService.assign_unit(
            db,
            incident_id=incident.id,
            ambulance_id=ambulance.id,
            hospital_id=hospital.id if hospital else None,
            notes=payload.notes,
            actor=_auth,
        )
    except AssignmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except AssignmentPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except AssignmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    now = utc_now()
    existing_route = (
        db.query(RouteInfo)
        .filter(RouteInfo.emergency_id == assignment_result.emergency_id)
        .first()
    )
    if existing_route:
        existing_route.distance_km = persist_dist_km
        existing_route.estimated_duration_minutes = persist_duration_min
        existing_route.route_geometry = persist_geom
        existing_route.source = "OSM_DIJKSTRA_CACHED_GRAPH"
        existing_route.updated_at = now
    else:
        db.add(
            RouteInfo(
                emergency_id=assignment_result.emergency_id,
                distance_km=persist_dist_km,
                estimated_duration_minutes=persist_duration_min,
                route_geometry=persist_geom,
                source="OSM_DIJKSTRA_CACHED_GRAPH",
                created_at=now,
                updated_at=now,
            )
        )

    AuditService.record(
        db,
        action="DISPATCH_APPROVED_EXECUTED",
        entity_type="emergency",
        entity_id=assignment_result.emergency_id,
        actor=_auth,
        after_state={
            "incident_id": incident.id,
            "assignment_id": assignment_result.id,
            "ambulance_id": ambulance.id,
            "hospital_id": hospital.id if hospital else None,
            "distance_km": persist_dist_km,
            "estimated_duration_minutes": persist_duration_min,
            "route_source": "OSM_DIJKSTRA_CACHED_GRAPH",
        },
        reason=payload.notes or "Explicit administrator dispatch approval with OSM road-network route.",
        commit=False,
    )
    db.commit()

    em = db.query(Emergency).filter(Emergency.id == assignment_result.emergency_id).first()
    mission = HandoverService.serialize_mission(db, em) if em else None

    return {
        "dispatched": True,
        "assignment": assignment_result,
        "route": osm_route,
        "mission": mission,
    }
