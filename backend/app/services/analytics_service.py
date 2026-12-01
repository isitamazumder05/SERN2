from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent
from app.services.fleet_service import _location_freshness
from app.services.hospital_service import _capacity_freshness


def _mean_minutes(values: List[float]) -> Optional[float]:
    if not values:
        return None
    return round(sum(values) / len(values), 2)


class AnalyticsService:
    """Computes real operational metrics strictly from persisted database tables."""

    @staticmethod
    def compute_summary(
        db: Session,
        *,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        inc_q = db.query(Incident)
        em_q = db.query(Emergency)
        assign_q = db.query(Assignment)

        if start_date:
            inc_q = inc_q.filter(Incident.created_at >= start_date)
            em_q = em_q.filter(Emergency.created_at >= start_date)
            assign_q = assign_q.filter(Assignment.assignment_timestamp >= start_date)
        if end_date:
            inc_q = inc_q.filter(Incident.created_at <= end_date)
            em_q = em_q.filter(Emergency.created_at <= end_date)
            assign_q = assign_q.filter(Assignment.assignment_timestamp <= end_date)

        incidents = inc_q.order_by(Incident.created_at.asc()).all()
        emergencies = em_q.all()
        assignments = assign_q.all()
        ambulances = db.query(Ambulance).all()
        hospitals = db.query(Hospital).all()

        # Incidents breakdown
        inc_by_status: Dict[str, int] = defaultdict(int)
        inc_by_category: Dict[str, int] = defaultdict(int)
        inc_by_severity: Dict[str, int] = defaultdict(int)
        inc_by_source: Dict[str, int] = defaultdict(int)
        daily_map: Dict[str, Dict[str, int]] = defaultdict(
            lambda: {"reported": 0, "verified": 0, "rejected": 0, "dispatched": 0, "resolved": 0}
        )

        verify_durations: List[float] = []
        dispatch_durations: List[float] = []
        resolution_durations: List[float] = []

        for inc in incidents:
            inc_by_status[inc.status] += 1
            inc_by_category[inc.category] += 1
            inc_by_severity[inc.severity] += 1
            inc_by_source[inc.source] += 1

            day_key = inc.created_at.strftime("%Y-%m-%d")
            daily_map[day_key]["reported"] += 1
            if inc.status == "REJECTED":
                daily_map[day_key]["rejected"] += 1
            elif inc.verified_at is not None or inc.status in {"VERIFIED", "DISPATCH_APPROVED", "AMBULANCE_ASSIGNED", "RESPONDING", "RESOLVED"}:
                daily_map[day_key]["verified"] += 1
            if inc.status in {"DISPATCH_APPROVED", "AMBULANCE_ASSIGNED", "RESPONDING", "RESOLVED"}:
                daily_map[day_key]["dispatched"] += 1
            if inc.status == "RESOLVED":
                daily_map[day_key]["resolved"] += 1

            if inc.verified_at and inc.created_at and inc.verified_at >= inc.created_at:
                verify_durations.append((inc.verified_at - inc.created_at).total_seconds() / 60.0)
            if inc.dispatch_approved_at and inc.verified_at and inc.dispatch_approved_at >= inc.verified_at:
                dispatch_durations.append((inc.dispatch_approved_at - inc.verified_at).total_seconds() / 60.0)
            if inc.resolved_at and inc.created_at and inc.resolved_at >= inc.created_at:
                resolution_durations.append((inc.resolved_at - inc.created_at).total_seconds() / 60.0)

        # Scene response durations from explicit AT_SCENE timeline or emergency timestamps
        scene_durations: List[float] = []
        for assign in assignments:
            inc_match = next((i for i in incidents if i.emergency_id == assign.emergency_id), None)
            if not inc_match:
                inc_match = db.query(Incident).filter(Incident.emergency_id == assign.emergency_id).first()
            if inc_match:
                scene_ev = (
                    db.query(IncidentEvent)
                    .filter(
                        IncidentEvent.incident_id == inc_match.id,
                        IncidentEvent.note.ilike("%AT_SCENE%"),
                    )
                    .order_by(IncidentEvent.created_at.asc())
                    .first()
                )
                if scene_ev and scene_ev.created_at >= assign.assignment_timestamp:
                    scene_durations.append((scene_ev.created_at - assign.assignment_timestamp).total_seconds() / 60.0)

        # Emergencies breakdown
        em_by_status: Dict[str, int] = defaultdict(int)
        em_by_acceptance: Dict[str, int] = defaultdict(int)
        for em in emergencies:
            em_by_status[em.status] += 1
            em_by_acceptance[em.hospital_acceptance_status] += 1

        # Assignments breakdown
        assign_by_status: Dict[str, int] = defaultdict(int)
        for a in assignments:
            assign_by_status[a.status] += 1

        # Fleet status breakdown
        fleet_by_status: Dict[str, int] = defaultdict(int)
        stale_loc_count = 0
        for amb in ambulances:
            fleet_by_status[amb.status] += 1
            if _location_freshness(amb.last_location_at)[1]:
                stale_loc_count += 1

        # Hospitals summary
        hosp_by_status: Dict[str, int] = defaultdict(int)
        stale_cap_count = 0
        gen_total = gen_avail = icu_total = icu_avail = trauma_total = trauma_avail = 0
        for hosp in hospitals:
            hosp_by_status[hosp.availability_status] += 1
            if _capacity_freshness(hosp.capacity_updated_at)[1]:
                stale_cap_count += 1
            gen_total += hosp.general_beds_total
            gen_avail += hosp.general_beds_available
            icu_total += hosp.icu_beds_total
            icu_avail += hosp.icu_beds_available
            trauma_total += hosp.trauma_capacity_total
            trauma_avail += hosp.trauma_capacity_available

        pending_count = inc_by_status["PENDING_VERIFICATION"] + inc_by_status["MORE_INFO_REQUESTED"] + inc_by_status["REPORTED"]
        verified_count = sum(
            inc_by_status[s]
            for s in ("VERIFIED", "DISPATCH_APPROVED", "AMBULANCE_ASSIGNED", "RESPONDING", "RESOLVED")
        )

        daily_trends = [{"date": d, **daily_map[d]} for d in sorted(daily_map.keys())]

        return {
            "filters": {
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": end_date.isoformat() if end_date else None,
            },
            "has_sufficient_data": len(incidents) > 0 or len(emergencies) > 0 or len(assignments) > 0,
            "incidents": {
                "total": len(incidents),
                "verified_count": verified_count,
                "rejected_count": inc_by_status["REJECTED"],
                "pending_count": pending_count,
                "resolved_count": inc_by_status["RESOLVED"],
                "by_status": dict(inc_by_status),
                "by_category": dict(inc_by_category),
                "by_severity": dict(inc_by_severity),
                "by_source": dict(inc_by_source),
            },
            "emergencies": {
                "total": len(emergencies),
                "dispatched_count": sum(em_by_status[s] for s in ("DISPATCHED", "EN_ROUTE", "AT_SCENE", "TRANSPORTING", "COMPLETED")),
                "completed_count": em_by_status["COMPLETED"],
                "by_status": dict(em_by_status),
                "by_hospital_acceptance": dict(em_by_acceptance),
            },
            "assignments": {
                "total": len(assignments),
                "by_status": dict(assign_by_status),
            },
            "fleet": {
                "total": len(ambulances),
                "active_count": sum(1 for a in ambulances if a.is_active),
                "approved_count": sum(1 for a in ambulances if a.approval_status == "APPROVED"),
                "stale_or_unreported_location_count": stale_loc_count,
                "by_status": dict(fleet_by_status),
            },
            "hospitals": {
                "total": len(hospitals),
                "active_count": sum(1 for h in hospitals if h.is_active),
                "approved_count": sum(1 for h in hospitals if h.approval_status == "APPROVED"),
                "stale_or_unreported_capacity_count": stale_cap_count,
                "by_availability_status": dict(hosp_by_status),
                "general_beds_total": gen_total,
                "general_beds_available": gen_avail,
                "icu_beds_total": icu_total,
                "icu_beds_available": icu_avail,
                "trauma_capacity_total": trauma_total,
                "trauma_capacity_available": trauma_avail,
            },
            "timing_metrics": {
                "avg_verification_minutes": {
                    "average_minutes": _mean_minutes(verify_durations),
                    "sample_size": len(verify_durations),
                    "definition": "Mean elapsed minutes from incident creation to administrator verification/rejection across incidents with verified_at.",
                },
                "avg_dispatch_approval_delay_minutes": {
                    "average_minutes": _mean_minutes(dispatch_durations),
                    "sample_size": len(dispatch_durations),
                    "definition": "Mean elapsed minutes between verification (verified_at) and dispatch approval (dispatch_approved_at).",
                },
                "avg_scene_arrival_minutes": {
                    "average_minutes": _mean_minutes(scene_durations),
                    "sample_size": len(scene_durations),
                    "definition": "Mean elapsed minutes from assignment timestamp to explicit AT_SCENE event.",
                },
                "avg_resolution_minutes": {
                    "average_minutes": _mean_minutes(resolution_durations),
                    "sample_size": len(resolution_durations),
                    "definition": "Mean elapsed minutes from incident creation to resolved_at across resolved/rejected incidents.",
                },
            },
            "daily_trends": daily_trends,
        }
