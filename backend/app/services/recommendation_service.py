from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.hospital import Hospital
from app.models.incident import Incident
from app.services.fleet_service import _location_freshness
from app.services.hospital_service import _capacity_freshness
from app.services.osm_routing_service import OSMRoutingService

SEVERITY_FACILITY_NEEDS = {
    "CRITICAL": "TRAUMA",
    "HIGH": "TRAUMA",
    "MODERATE": "EMERGENCY",
    "LOW": "EMERGENCY",
}

CATEGORY_FACILITY_HINTS = {
    "FIRE_TRAUMA": "BURN",
    "MULTI_VEHICLE": "TRAUMA",
    "MEDICAL_EMERGENCY": "ICU",
    "ROAD_CRASH": "TRAUMA",
    "PEDESTRIAN": "TRAUMA",
}


class RecommendationService:
    """
    Advisory multi-factor recommendation engine for ambulances and hospitals.
    - Uses real OSM road-network Dijkstra distance/ETA (never straight-line distance).
    - Excludes ineligible or unroutable candidates with transparent explanations.
    - Separates confirmed live capacity/location data from stale or unreported values.
    """

    @staticmethod
    def recommend_for_incident(
        db: Session,
        *,
        incident: Incident,
        required_facility: Optional[str] = None,
        optimization: str = "DISTANCE",
        graph: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        recommended_ambulances: List[Dict[str, Any]] = []
        excluded_ambulances: List[Dict[str, Any]] = []

        ambulances = db.query(Ambulance).order_by(Ambulance.id.asc()).all()
        active_assigned_amb_ids = {
            row[0]
            for row in db.query(Assignment.ambulance_id).filter(Assignment.status == "ACTIVE").all()
        }

        for amb in ambulances:
            reasons: List[str] = []
            if not amb.is_active:
                reasons.append("Unit is deactivated (is_active=False).")
            if amb.approval_status != "APPROVED":
                reasons.append(f"Unit approval status is '{amb.approval_status}', not APPROVED.")
            if amb.status != "AVAILABLE":
                reasons.append(f"Unit operational status is '{amb.status}', not AVAILABLE.")
            if amb.id in active_assigned_amb_ids:
                reasons.append("Unit currently holds an active assignment.")

            if reasons:
                excluded_ambulances.append({
                    "ambulance_id": amb.id,
                    "ambulance_code": amb.ambulance_code,
                    "registration_number": amb.registration_number,
                    "exclusion_reasons": reasons,
                })
                continue

            route = OSMRoutingService.calculate_route(
                amb.latitude,
                amb.longitude,
                incident.latitude,
                incident.longitude,
                graph=graph,
                optimization=optimization,
            )
            if not route["route_available"]:
                excluded_ambulances.append({
                    "ambulance_id": amb.id,
                    "ambulance_code": amb.ambulance_code,
                    "registration_number": amb.registration_number,
                    "exclusion_reasons": [
                        f"Route unavailable ({route.get('error_code')}): {route.get('reason')}"
                    ],
                })
                continue

            freshness, is_stale, age_seconds = _location_freshness(amb.last_location_at)
            warnings: List[str] = []
            freshness_penalty = 0.0
            if freshness == "UNREPORTED":
                warnings.append("Location has no recent telemetry update (UNREPORTED); using last stored coordinates.")
                freshness_penalty = 100.0
            elif is_stale:
                warnings.append("Location report is STALE beyond configured threshold; coordinates may be outdated.")
                freshness_penalty = 40.0

            vehicle_bonus = 0.0
            if incident.severity in {"CRITICAL", "HIGH"} and amb.vehicle_type in {"ICU_MOBILE", "ALS"}:
                vehicle_bonus = -1.5

            road_km = float(route["distance_km"])
            eta_min = float(route["estimated_duration_minutes"])
            # Confirmed GPS freshness ranks strictly ahead of stale/unreported units when reachable
            score = round(freshness_penalty + road_km + (eta_min * 0.5) + vehicle_bonus, 3)

            recommended_ambulances.append({
                "ambulance_id": amb.id,
                "ambulance_code": amb.ambulance_code,
                "registration_number": amb.registration_number,
                "vehicle_type": amb.vehicle_type,
                "status": amb.status,
                "location_freshness": freshness,
                "is_location_stale": is_stale,
                "location_age_seconds": age_seconds,
                "location_confirmed": not is_stale,
                "road_distance_km": road_km,
                "graph_distance_km": route["graph_distance_km"],
                "estimated_duration_minutes": eta_min,
                "eta_is_estimate": route["eta_is_estimate"],
                "eta_label": route["eta_label"],
                "road_names": route["road_names"],
                "route_geometry": route["route_geometry"],
                "leaflet_latlngs": route["leaflet_latlngs"],
                "warnings": warnings,
                "score": score,
                "score_factors": {
                    "road_distance_km": road_km,
                    "estimated_duration_minutes": eta_min,
                    "freshness_penalty": freshness_penalty,
                    "vehicle_match_bonus": vehicle_bonus,
                },
            })

        recommended_ambulances.sort(key=lambda item: (item["score"], item["road_distance_km"], item["ambulance_id"]))

        # Evaluate destination hospitals
        recommended_hospitals: List[Dict[str, Any]] = []
        excluded_hospitals: List[Dict[str, Any]] = []
        target_facility = (
            required_facility.strip().upper()
            if required_facility
            else CATEGORY_FACILITY_HINTS.get(incident.category, SEVERITY_FACILITY_NEEDS.get(incident.severity, "EMERGENCY"))
        )

        hospitals = db.query(Hospital).order_by(Hospital.id.asc()).all()
        for hosp in hospitals:
            reasons: List[str] = []
            if not hosp.is_active:
                reasons.append("Hospital is inactive (is_active=False).")
            if hosp.approval_status != "APPROVED":
                reasons.append(f"Hospital approval status is '{hosp.approval_status}', not APPROVED.")
            if hosp.availability_status in {"CLOSED", "FULL"}:
                reasons.append(f"Hospital availability status is '{hosp.availability_status}'.")

            facs = {f.upper() for f in (hosp.facilities or [])}
            if target_facility and target_facility not in facs and "EMERGENCY" not in facs:
                reasons.append(f"Hospital lacks required '{target_facility}' or 'EMERGENCY' capability.")

            cap_freshness, cap_is_stale, cap_age_seconds = _capacity_freshness(hosp.capacity_updated_at)
            has_confirmed_capacity = (not cap_is_stale) and (hosp.availability_status in {"OPEN", "LIMITED"})
            total_avail_beds = (
                hosp.general_beds_available + hosp.icu_beds_available + hosp.trauma_capacity_available
            )
            if has_confirmed_capacity and total_avail_beds <= 0:
                reasons.append("Confirmed capacity report shows zero available general, ICU, or trauma beds.")

            if reasons:
                excluded_hospitals.append({
                    "hospital_id": hosp.id,
                    "hospital_code": hosp.hospital_code,
                    "name": hosp.name,
                    "exclusion_reasons": reasons,
                })
                continue

            route = OSMRoutingService.calculate_route(
                incident.latitude,
                incident.longitude,
                hosp.latitude,
                hosp.longitude,
                graph=graph,
                optimization=optimization,
            )
            if not route["route_available"]:
                excluded_hospitals.append({
                    "hospital_id": hosp.id,
                    "hospital_code": hosp.hospital_code,
                    "name": hosp.name,
                    "exclusion_reasons": [
                        f"Route unavailable ({route.get('error_code')}): {route.get('reason')}"
                    ],
                })
                continue

            warnings = []
            capacity_penalty = 0.0
            if cap_freshness == "UNREPORTED":
                warnings.append("Capacity has NEVER been reported (UNREPORTED); bed availability is unverified.")
                capacity_penalty = 120.0
            elif cap_is_stale:
                warnings.append("Capacity information is STALE; do not treat stored bed counts as confirmed live availability.")
                capacity_penalty = 65.0
            elif hosp.availability_status == "LIMITED":
                warnings.append("Hospital reports LIMITED bed availability.")
                capacity_penalty = 5.0

            facility_match = target_facility in facs
            if not facility_match:
                warnings.append(f"Hospital has EMERGENCY care but does not explicitly list '{target_facility}'.")
                capacity_penalty += 15.0

            if incident.severity == "CRITICAL" and has_confirmed_capacity and hosp.trauma_capacity_available <= 0 and hosp.icu_beds_available <= 0:
                warnings.append("No available Trauma or ICU beds confirmed for CRITICAL incident.")
                capacity_penalty += 25.0

            road_km = float(route["distance_km"])
            eta_min = float(route["estimated_duration_minutes"])
            score = round(capacity_penalty + road_km + (eta_min * 0.5), 3)

            recommended_hospitals.append({
                "hospital_id": hosp.id,
                "hospital_code": hosp.hospital_code,
                "name": hosp.name,
                "facilities": list(hosp.facilities or []),
                "facility_match": facility_match,
                "target_facility": target_facility,
                "availability_status": hosp.availability_status,
                "capacity_freshness": cap_freshness,
                "is_capacity_stale": cap_is_stale,
                "has_confirmed_capacity": has_confirmed_capacity,
                "capacity_age_seconds": cap_age_seconds,
                "general_beds_available": hosp.general_beds_available if not cap_is_stale else None,
                "icu_beds_available": hosp.icu_beds_available if not cap_is_stale else None,
                "trauma_capacity_available": hosp.trauma_capacity_available if not cap_is_stale else None,
                "last_reported_beds": {
                    "general_beds_available": hosp.general_beds_available,
                    "icu_beds_available": hosp.icu_beds_available,
                    "trauma_capacity_available": hosp.trauma_capacity_available,
                },
                "road_distance_km": road_km,
                "graph_distance_km": route["graph_distance_km"],
                "estimated_duration_minutes": eta_min,
                "eta_is_estimate": route["eta_is_estimate"],
                "eta_label": route["eta_label"],
                "road_names": route["road_names"],
                "route_geometry": route["route_geometry"],
                "leaflet_latlngs": route["leaflet_latlngs"],
                "warnings": warnings,
                "score": score,
                "score_factors": {
                    "road_distance_km": road_km,
                    "estimated_duration_minutes": eta_min,
                    "capacity_freshness_penalty": capacity_penalty,
                    "facility_match": facility_match,
                },
            })

        recommended_hospitals.sort(key=lambda item: (item["score"], item["road_distance_km"], item["hospital_id"]))

        return {
            "advisory_only": True,
            "requires_admin_approval": True,
            "target_facility": target_facility,
            "recommended_ambulances": recommended_ambulances,
            "excluded_ambulances": excluded_ambulances,
            "recommended_hospitals": recommended_hospitals,
            "excluded_hospitals": excluded_hospitals,
        }
