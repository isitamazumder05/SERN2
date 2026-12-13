from collections import defaultdict
from datetime import datetime, timezone
import statistics
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent
from app.services.fleet_service import _location_freshness
from app.services.hospital_service import _capacity_freshness


def _to_utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize timezone-aware datetimes to naive UTC to match DB UTC storage."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _compute_timing_stats(values: List[float], definition: str) -> Dict[str, Any]:
    """Compute IEEE-grade descriptive statistics for elapsed-minute observations."""
    n = len(values)
    if n == 0:
        return {
            "average_minutes": None,
            "median_minutes": None,
            "std_dev_minutes": None,
            "q1_minutes": None,
            "q3_minutes": None,
            "iqr_minutes": None,
            "min_minutes": None,
            "max_minutes": None,
            "sample_size": 0,
            "unit": "minutes",
            "definition": definition,
        }

    ordered = sorted(values)
    mean_val = round(sum(ordered) / n, 2)
    median_val = round(statistics.median(ordered), 2)
    std_dev_val = round(statistics.stdev(ordered), 2) if n >= 2 else None
    if n == 1:
        q1_val = round(ordered[0], 2)
        q3_val = round(ordered[0], 2)
        iqr_val = 0.0
    else:
        q1_raw, _, q3_raw = statistics.quantiles(ordered, n=4, method="inclusive")
        q1_val = round(q1_raw, 2)
        q3_val = round(q3_raw, 2)
        iqr_val = round(q3_raw - q1_raw, 2)

    return {
        "average_minutes": mean_val,
        "median_minutes": median_val,
        "std_dev_minutes": std_dev_val,
        "q1_minutes": q1_val,
        "q3_minutes": q3_val,
        "iqr_minutes": iqr_val,
        "min_minutes": round(ordered[0], 2),
        "max_minutes": round(ordered[-1], 2),
        "sample_size": n,
        "unit": "minutes",
        "definition": definition,
    }


class AnalyticsService:
    """Computes real operational metrics strictly from persisted operational database tables."""

    @staticmethod
    def compute_summary(
        db: Session,
        *,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        start_utc = _to_utc_naive(start_date)
        end_utc = _to_utc_naive(end_date)

        inc_q = db.query(Incident)
        em_q = db.query(Emergency)
        assign_q = db.query(Assignment)

        if start_utc:
            inc_q = inc_q.filter(Incident.created_at >= start_utc)
            em_q = em_q.filter(Emergency.created_at >= start_utc)
            assign_q = assign_q.filter(Assignment.assignment_timestamp >= start_utc)
        if end_utc:
            inc_q = inc_q.filter(Incident.created_at <= end_utc)
            em_q = em_q.filter(Emergency.created_at <= end_utc)
            assign_q = assign_q.filter(Assignment.assignment_timestamp <= end_utc)

        all_incidents = inc_q.order_by(Incident.created_at.asc()).all()
        incidents = [i for i in all_incidents if (i.source or "").upper() != "SIMULATED"]
        simulated_excluded_count = len(all_incidents) - len(incidents)
        simulated_emergency_ids = {
            i.emergency_id for i in all_incidents if (i.source or "").upper() == "SIMULATED" and i.emergency_id is not None
        }

        emergencies = [e for e in em_q.all() if e.id not in simulated_emergency_ids]
        assignments = [a for a in assign_q.all() if a.emergency_id not in simulated_emergency_ids]
        ambulances = db.query(Ambulance).all()
        hospitals = db.query(Hospital).all()

        # Incidents breakdown (operational records only)
        inc_by_status: Dict[str, int] = defaultdict(int)
        inc_by_category: Dict[str, int] = defaultdict(int)
        inc_by_severity: Dict[str, int] = defaultdict(int)
        inc_by_source: Dict[str, int] = defaultdict(int)
        daily_map: Dict[str, Dict[str, int]] = defaultdict(
            lambda: {"reported": 0, "verified": 0, "rejected": 0, "dispatched": 0, "resolved": 0}
        )

        verify_durations: List[float] = []
        rejected_decision_durations: List[float] = []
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
            elif inc.verified_at is not None or inc.status in {
                "VERIFIED",
                "DISPATCH_APPROVED",
                "AMBULANCE_ASSIGNED",
                "RESPONDING",
                "RESOLVED",
            }:
                daily_map[day_key]["verified"] += 1
            if inc.status in {"DISPATCH_APPROVED", "AMBULANCE_ASSIGNED", "RESPONDING", "RESOLVED"}:
                daily_map[day_key]["dispatched"] += 1
            if inc.status == "RESOLVED":
                daily_map[day_key]["resolved"] += 1

            # Separate verified triage time from rejected decision time
            if inc.status == "REJECTED":
                decision_ts = inc.verified_at or inc.resolved_at
                if decision_ts and inc.created_at and decision_ts >= inc.created_at:
                    rejected_decision_durations.append((decision_ts - inc.created_at).total_seconds() / 60.0)
            else:
                if inc.verified_at and inc.created_at and inc.verified_at >= inc.created_at:
                    verify_durations.append((inc.verified_at - inc.created_at).total_seconds() / 60.0)
                if inc.dispatch_approved_at and inc.verified_at and inc.dispatch_approved_at >= inc.verified_at:
                    dispatch_durations.append((inc.dispatch_approved_at - inc.verified_at).total_seconds() / 60.0)

            # Resolution time strictly for RESOLVED incidents (never REJECTED)
            if inc.status == "RESOLVED" and inc.resolved_at and inc.created_at and inc.resolved_at >= inc.created_at:
                resolution_durations.append((inc.resolved_at - inc.created_at).total_seconds() / 60.0)

        # Scene response durations from explicit AT_SCENE timeline event
        scene_durations: List[float] = []
        for assign in assignments:
            inc_match = next((i for i in incidents if i.emergency_id == assign.emergency_id), None)
            if not inc_match:
                candidate = db.query(Incident).filter(Incident.emergency_id == assign.emergency_id).first()
                if candidate and (candidate.source or "").upper() != "SIMULATED":
                    inc_match = candidate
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

        # Fleet status & utilization snapshot
        fleet_by_status: Dict[str, int] = defaultdict(int)
        stale_loc_count = 0
        on_mission_statuses = {"ASSIGNED", "EN_ROUTE", "AT_SCENE", "TRANSPORTING", "AT_HOSPITAL"}
        on_mission_count = 0
        for amb in ambulances:
            fleet_by_status[amb.status] += 1
            if amb.is_active and amb.approval_status == "APPROVED" and amb.status in on_mission_statuses:
                on_mission_count += 1
            if _location_freshness(amb.last_location_at)[1]:
                stale_loc_count += 1

        active_approved_fleet = sum(1 for a in ambulances if a.is_active and a.approval_status == "APPROVED")
        utilization_pct = round((on_mission_count / active_approved_fleet) * 100.0, 1) if active_approved_fleet else 0.0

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

        pending_count = (
            inc_by_status["PENDING_VERIFICATION"]
            + inc_by_status["MORE_INFO_REQUESTED"]
            + inc_by_status["REPORTED"]
        )
        verified_count = sum(
            inc_by_status[s]
            for s in ("VERIFIED", "DISPATCH_APPROVED", "AMBULANCE_ASSIGNED", "RESPONDING", "RESOLVED")
        )

        daily_trends = [{"date": d, **daily_map[d]} for d in sorted(daily_map.keys())]

        return {
            "filters": {
                "start_date": start_utc.isoformat() if start_utc else None,
                "end_date": end_utc.isoformat() if end_utc else None,
                "timezone": "UTC",
            },
            "dataset_integrity": {
                "operational_incidents_included": len(incidents),
                "legacy_simulated_incidents_excluded": simulated_excluded_count,
                "simulations_excluded_from_operational_kpis": True,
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
                "dispatched_count": sum(
                    em_by_status[s] for s in ("DISPATCHED", "EN_ROUTE", "AT_SCENE", "TRANSPORTING", "COMPLETED")
                ),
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
                "on_mission_count": on_mission_count,
                "utilization_rate_percent": utilization_pct,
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
                "avg_verification_minutes": _compute_timing_stats(
                    verify_durations,
                    "Elapsed minutes from incident creation to administrator verification (excludes REJECTED and pending incidents).",
                ),
                "avg_rejected_decision_minutes": _compute_timing_stats(
                    rejected_decision_durations,
                    "Elapsed minutes from incident creation to administrator rejection decision across REJECTED incidents.",
                ),
                "avg_dispatch_approval_delay_minutes": _compute_timing_stats(
                    dispatch_durations,
                    "Elapsed minutes between verification (verified_at) and dispatch approval (dispatch_approved_at).",
                ),
                "avg_scene_arrival_minutes": _compute_timing_stats(
                    scene_durations,
                    "Elapsed minutes from assignment timestamp to earliest AT_SCENE timeline event.",
                ),
                "avg_resolution_minutes": _compute_timing_stats(
                    resolution_durations,
                    "Elapsed minutes from incident creation to resolved_at strictly across RESOLVED operational incidents.",
                ),
            },
            "daily_trends": daily_trends,
        }
