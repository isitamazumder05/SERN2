from datetime import timedelta
import os
import sqlite3
import subprocess
import sys
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.audit_log import AuditLog
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident, IncidentEvent
from app.models.notification import Notification
from app.models.route import RouteInfo
from app.models.user import User
from app.routes.auth import hash_password
from app.services.osm_routing_service import InvalidGraphError, OSMRoutingService, validate_graph
from app.utils.datetime_utils import utc_now
from app.utils.distance import haversine_distance
from tests.conftest import make_auth_headers


def _make_user(db: Session, role: str, *, credential_id=None, ambulance_id=None, hospital_id=None):
    slug = role.lower().replace(" ", "_")
    user = User(
        name=f"M4 {role}",
        email=f"{slug}_{uuid.uuid4().hex[:8]}@test.sern.local",
        password_hash=hash_password("M4TestPass!2026"),
        role=role,
        credential_id=credential_id,
        ambulance_id=ambulance_id,
        hospital_id=hospital_id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    hdrs = make_auth_headers(
        role=role,
        sub=str(user.id),
        email=user.email,
        name=user.name,
        credential_id=credential_id,
        ambulance_id=ambulance_id,
        hospital_id=hospital_id,
    )
    return user, hdrs


def _create_dispatch_approved_incident(
    client: TestClient,
    cit_hdrs: dict,
    admin_hdrs: dict,
    *,
    lat: float = 12.9716,
    lon: float = 77.5946,
    severity: str = "HIGH",
    category: str = "ROAD_CRASH",
    desc: str = "Junction multi-vehicle collision",
) -> dict:
    created = client.post(
        "/api/v1/incidents",
        headers=cit_hdrs,
        json={
            "category": category,
            "severity": severity,
            "description": desc,
            "latitude": lat,
            "longitude": lon,
            "address_label": "MG Road Junction, Bengaluru",
        },
    )
    assert created.status_code == 201
    inc_id = created.json()["id"]
    assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={"reason": "Verified visually"}, headers=admin_hdrs).status_code == 200
    approved = client.post(
        f"/api/v1/incidents/{inc_id}/approve-dispatch",
        json={"reason": "Dispatch approved by command"},
        headers=admin_hdrs,
    )
    assert approved.status_code == 200
    return approved.json()


def test_osm_dijkstra_routing_edges_detour_and_no_straight_line_fallback(
    client: TestClient, db_session: Session, monkeypatch
):
    # Custom detour graph: A(12.95, 77.55) <-> C(12.99, 77.58) <-> B(12.95, 77.61) (no direct A<->B edge)
    detour_graph = {
        "source": "TEST_OSM",
        "osm_region": "Test Grid",
        "coverage_bbox": {"min_lat": 12.90, "max_lat": 13.05, "min_lon": 77.50, "max_lon": 77.65},
        "max_snap_distance_km": 5.0,
        "nodes": {
            "A": {"latitude": 12.95, "longitude": 77.55},
            "B": {"latitude": 12.95, "longitude": 77.61},
            "C": {"latitude": 12.99, "longitude": 77.58},
            "ISLAND": {"latitude": 13.03, "longitude": 77.63},
        },
        "edges": [
            {
                "id": "e1",
                "u": "A",
                "v": "C",
                "name": "North Arterial Rd",
                "distance_km": 6.4,
                "free_speed_kmh": 32.0,
                "oneway": False,
                "waypoints": [[77.55, 12.95], [77.58, 12.99]],
            },
            {
                "id": "e2",
                "u": "C",
                "v": "B",
                "name": "East Ring Rd",
                "distance_km": 6.6,
                "free_speed_kmh": 44.0,
                "oneway": False,
                "waypoints": [[77.58, 12.99], [77.61, 12.95]],
            },
        ],
    }

    direct_km = haversine_distance(12.95, 77.55, 12.95, 77.61)
    route = OSMRoutingService.calculate_route(12.95, 77.55, 12.95, 77.61, graph=detour_graph)
    assert route["route_available"] is True
    assert route["path_node_ids"] == ["A", "C", "B"]
    assert route["distance_km"] == 13.0
    assert route["distance_km"] > direct_km + 5.0  # Strictly NOT straight-line Haversine
    # Expected minutes: 6.4/32*60 (12.0m) + 6.6/44*60 (9.0m) = 21.0 min (independent speed-based ETA)
    assert route["estimated_duration_minutes"] == 21.0
    assert route["eta_is_estimate"] is True
    assert "estimate" in route["eta_label"].lower()
    assert route["road_names"] == ["North Arterial Rd", "East Ring Rd"]

    # Disconnected node MUST fail explicitly rather than falling back to straight-line distance
    disconnected = OSMRoutingService.calculate_route(12.95, 77.55, 13.03, 77.63, graph=detour_graph)
    assert disconnected["route_available"] is False
    assert disconnected["status"] == "UNAVAILABLE"
    assert disconnected["error_code"] == "DISCONNECTED_ROAD_NETWORK"
    assert disconnected["distance_km"] is None

    # Default Bengaluru cached extract: outside coverage must return explicit failure
    outside = OSMRoutingService.calculate_route(28.6139, 77.2090, 12.9716, 77.5946)
    assert outside["route_available"] is False
    assert outside["error_code"] == "OUTSIDE_COVERAGE_AREA"
    assert outside["distance_km"] is None

    # Invalid graph validation catches corrupted edge weights
    bad_graph = {
        "nodes": {"A": {"latitude": 12.95, "longitude": 77.55}, "B": {"latitude": 12.99, "longitude": 77.61}},
        "edges": [{"id": "bad", "u": "A", "v": "B", "distance_km": 0.1, "free_speed_kmh": 40.0}],
    }
    try:
        validate_graph(bad_graph)
        assert False, "Expected InvalidGraphError for impossibly short edge"
    except InvalidGraphError:
        pass

    _, admin_hdrs = _make_user(db_session, "Administrator")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")

    # API route check & RBAC
    assert client.get("/api/v1/routing/status", headers=cit_hdrs).status_code == 403
    status_resp = client.get("/api/v1/routing/status", headers=admin_hdrs)
    assert status_resp.status_code == 200
    assert status_resp.json()["cached"] is True
    assert status_resp.json()["node_count"] >= 15

    api_route = client.post(
        "/api/v1/routing/route",
        headers=admin_hdrs,
        json={"origin_lat": 12.9716, "origin_lon": 77.5946, "dest_lat": 12.9352, "dest_lon": 77.6245},
    )
    assert api_route.status_code == 200
    body = api_route.json()
    assert body["route_available"] is True
    assert body["eta_is_estimate"] is True
    assert "OpenStreetMap" in body["attribution"]
    assert len(body["leaflet_latlngs"]) >= 2

    # Overpass failure degrades gracefully without breaking cached routing
    class _OfflineClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            raise RuntimeError("Offline sandbox")

    monkeypatch.setattr("app.services.osm_routing_service.httpx.Client", _OfflineClient)
    refresh_resp = client.post("/api/v1/routing/refresh-osm", headers=admin_hdrs, json={})
    assert refresh_resp.status_code == 200
    assert refresh_resp.json()["refreshed"] is False
    assert refresh_resp.json()["live_osm_available"] is False


def test_dispatch_simulator_non_mutating_and_transparent_exclusions(
    client: TestClient, db_session: Session
):
    _, admin_hdrs = _make_user(db_session, "Administrator")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")
    _, amb_hdrs = _make_user(db_session, "Ambulance Staff")
    _, hosp_hdrs = _make_user(db_session, "Hospital Staff")

    inc = _create_dispatch_approved_incident(client, cit_hdrs, admin_hdrs, lat=12.9750, lon=77.6000)

    now = utc_now()
    amb_live = Ambulance(
        registration_number="KA-01-SIM-1",
        ambulance_code="AMB-SIM-LIVE",
        vehicle_type="ALS",
        latitude=12.9716,
        longitude=77.5946,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=now - timedelta(minutes=2),
    )
    amb_unreported = Ambulance(
        registration_number="KA-01-SIM-2",
        ambulance_code="AMB-SIM-UNREP",
        vehicle_type="BLS",
        latitude=12.9740,
        longitude=77.5990,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=None,
    )
    amb_hold = Ambulance(
        registration_number="KA-01-SIM-3",
        ambulance_code="AMB-SIM-HOLD",
        vehicle_type="ALS",
        latitude=12.9745,
        longitude=77.5995,
        status="ON_HOLD",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=now,
    )
    amb_out_of_area = Ambulance(
        registration_number="KA-99-OUT-4",
        ambulance_code="AMB-SIM-OUT",
        vehicle_type="BLS",
        latitude=28.6139,
        longitude=77.2090,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=now,
    )
    db_session.add_all([amb_live, amb_unreported, amb_hold, amb_out_of_area])

    hosp_good = Hospital(
        hospital_code="HOSP-SIM-GOOD",
        name="Central Trauma Center",
        address="Richmond Road, Bengaluru",
        contact_information="+91-80-2222-1111",
        latitude=12.9780,
        longitude=77.6100,
        general_beds_available=14,
        icu_beds_available=5,
        trauma_capacity_available=4,
        facilities=["TRAUMA", "ICU", "EMERGENCY"],
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=now - timedelta(minutes=5),
    )
    hosp_stale = Hospital(
        hospital_code="HOSP-SIM-STALE",
        name="Unconfirmed Capacity Clinic",
        address="Indiranagar 100ft Rd, Bengaluru",
        contact_information="+91-80-2222-2222",
        latitude=12.9760,
        longitude=77.6020,
        general_beds_available=10,
        icu_beds_available=2,
        trauma_capacity_available=2,
        facilities=["TRAUMA"],
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=now - timedelta(hours=3),
    )
    hosp_closed = Hospital(
        hospital_code="HOSP-SIM-CLOSED",
        name="Closed Overflow Unit",
        address="Shivajinagar, Bengaluru",
        contact_information="+91-80-2222-3333",
        latitude=12.9750,
        longitude=77.6010,
        general_beds_available=0,
        icu_beds_available=0,
        trauma_capacity_available=0,
        facilities=["EMERGENCY"],
        availability_status="CLOSED",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=now,
    )
    db_session.add_all([hosp_good, hosp_stale, hosp_closed])
    db_session.commit()

    # Non-Admin RBAC check
    for non_admin in (cit_hdrs, amb_hdrs, hosp_hdrs):
        assert client.post("/api/v1/dispatch/simulate", json={"incident_id": inc["id"]}, headers=non_admin).status_code == 403
        assert client.post(
            "/api/v1/dispatch/approve",
            json={"incident_id": inc["id"], "ambulance_id": amb_live.id},
            headers=non_admin,
        ).status_code == 403

    # Capture strict DB baseline counts before simulation
    baseline_counts = (
        db_session.query(Incident).count(),
        db_session.query(Emergency).count(),
        db_session.query(Assignment).count(),
        db_session.query(Notification).count(),
        db_session.query(AuditLog).count(),
        db_session.query(RouteInfo).count(),
        db_session.query(IncidentEvent).count(),
    )

    sim_resp = client.post(
        "/api/v1/dispatch/simulate",
        headers=admin_hdrs,
        json={"incident_id": inc["id"], "optimization": "DISTANCE"},
    )
    assert sim_resp.status_code == 200
    data = sim_resp.json()
    assert data["simulated"] is True
    assert data["non_mutating"] is True

    # Live-telemetry unit ranks ahead of unreported unit even if slightly farther
    rec_codes = [u["ambulance_code"] for u in data["recommended_ambulances"]]
    assert "AMB-SIM-LIVE" in rec_codes
    assert "AMB-SIM-UNREP" in rec_codes
    assert rec_codes.index("AMB-SIM-LIVE") < rec_codes.index("AMB-SIM-UNREP")

    # Excluded units explain exact operational & OSM routing reasons
    excl_amb_map = {u["ambulance_code"]: " ".join(u["exclusion_reasons"]) for u in data["excluded_ambulances"]}
    assert "ON_HOLD" in excl_amb_map["AMB-SIM-HOLD"]
    assert "OUTSIDE_COVERAGE_AREA" in excl_amb_map["AMB-SIM-OUT"]

    # Confirmed live capacity hospital outranks stale hospital (stale is explicitly flagged, never treated as confirmed)
    hosp_map = {h["hospital_code"]: h for h in data["recommended_hospitals"]}
    assert hosp_map["HOSP-SIM-GOOD"]["has_confirmed_capacity"] is True
    assert hosp_map["HOSP-SIM-STALE"]["has_confirmed_capacity"] is False
    assert hosp_map["HOSP-SIM-STALE"]["capacity_freshness"] == "STALE"
    assert [h["hospital_code"] for h in data["recommended_hospitals"]].index("HOSP-SIM-GOOD") < [
        h["hospital_code"] for h in data["recommended_hospitals"]
    ].index("HOSP-SIM-STALE")

    excl_hosp_codes = {h["hospital_code"] for h in data["excluded_hospitals"]}
    assert "HOSP-SIM-CLOSED" in excl_hosp_codes

    # STRICT NON-MUTATION ASSERTION: zero database side effects from simulator
    after_counts = (
        db_session.query(Incident).count(),
        db_session.query(Emergency).count(),
        db_session.query(Assignment).count(),
        db_session.query(Notification).count(),
        db_session.query(AuditLog).count(),
        db_session.query(RouteInfo).count(),
        db_session.query(IncidentEvent).count(),
    )
    assert after_counts == baseline_counts
    db_session.refresh(amb_live)
    assert amb_live.status == "AVAILABLE"


def test_dispatch_approve_executes_osm_route_and_rejects_unapproved_incident(
    client: TestClient, db_session: Session
):
    _, admin_hdrs = _make_user(db_session, "Administrator")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")

    # Verify-only incident (NOT DISPATCH_APPROVED yet) must be blocked by /dispatch/approve
    inc_raw = client.post(
        "/api/v1/incidents",
        headers=cit_hdrs,
        json={
            "category": "MEDICAL_EMERGENCY",
            "severity": "CRITICAL",
            "description": "Unapproved cardiac emergency",
            "latitude": 12.9716,
            "longitude": 77.5946,
        },
    ).json()
    client.post(f"/api/v1/incidents/{inc_raw['id']}/verify", json={"reason": "Verified"}, headers=admin_hdrs)

    amb_ok = Ambulance(
        registration_number="KA-01-DSP-1",
        ambulance_code="AMB-DSP-1",
        vehicle_type="ALS",
        latitude=12.9352,
        longitude=77.6245,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=utc_now(),
    )
    amb_outside = Ambulance(
        registration_number="KA-99-DSP-OUT",
        ambulance_code="AMB-DSP-OUT",
        vehicle_type="BLS",
        latitude=28.61,
        longitude=77.20,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=utc_now(),
    )
    hosp_ok = Hospital(
        hospital_code="HOSP-DSP-1",
        name="City Trauma Hospital",
        address="Cunningham Road, Bengaluru",
        contact_information="+91-80-2222-4444",
        latitude=12.9890,
        longitude=77.5900,
        general_beds_available=8,
        icu_beds_available=3,
        trauma_capacity_available=2,
        facilities=["TRAUMA", "ICU"],
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=utc_now(),
    )
    db_session.add_all([amb_ok, amb_outside, hosp_ok])
    db_session.commit()

    # Blocked when incident is only VERIFIED (not DISPATCH_APPROVED)
    not_approved_resp = client.post(
        "/api/v1/dispatch/approve",
        headers=admin_hdrs,
        json={"incident_id": inc_raw["id"], "ambulance_id": amb_ok.id, "hospital_id": hosp_ok.id},
    )
    assert not_approved_resp.status_code == 409

    # Explicit dispatch approval transition first
    client.post(f"/api/v1/incidents/{inc_raw['id']}/approve-dispatch", json={"reason": "Command approved"}, headers=admin_hdrs)

    # Blocked if ambulance lacks routable OSM road path (no straight-line fallback allowed)
    unroutable_resp = client.post(
        "/api/v1/dispatch/approve",
        headers=admin_hdrs,
        json={"incident_id": inc_raw["id"], "ambulance_id": amb_outside.id, "hospital_id": hosp_ok.id},
    )
    assert unroutable_resp.status_code == 409
    assert db_session.query(Assignment).count() == 0

    # Valid explicit dispatch approval persists assignment, OSM RouteInfo, and audit event
    dispatch_resp = client.post(
        "/api/v1/dispatch/approve",
        headers=admin_hdrs,
        json={
            "incident_id": inc_raw["id"],
            "ambulance_id": amb_ok.id,
            "hospital_id": hosp_ok.id,
            "notes": "Confirmed trauma routing via OSM shortest road path",
        },
    )
    assert dispatch_resp.status_code == 201
    payload = dispatch_resp.json()
    assert payload["dispatched"] is True
    assert payload["route"]["route_available"] is True
    assert payload["route"]["eta_is_estimate"] is True
    assert payload["mission"]["hospital_acceptance_status"] == "PENDING_ACCEPTANCE"

    saved_route = db_session.query(RouteInfo).filter(RouteInfo.emergency_id == payload["assignment"]["emergency_id"]).first()
    assert saved_route is not None
    assert saved_route.source == "OSM_DIJKSTRA_CACHED_GRAPH"
    assert saved_route.distance_km > 0

    audits = {row.action for row in db_session.query(AuditLog).all()}
    assert "DISPATCH_APPROVED_EXECUTED" in audits
    assert "AMBULANCE_ASSIGNED" in audits

    # Duplicate dispatch blocked cleanly
    dup_resp = client.post(
        "/api/v1/dispatch/approve",
        headers=admin_hdrs,
        json={"incident_id": inc_raw["id"], "ambulance_id": amb_ok.id, "hospital_id": hosp_ok.id},
    )
    assert dup_resp.status_code == 409


def test_hospital_accept_reject_and_explicit_handover_enforcement(
    client: TestClient, db_session: Session
):
    _, admin_hdrs = _make_user(db_session, "Administrator")
    cit_user, cit_hdrs = _make_user(db_session, "Public Citizen")

    hosp_a = Hospital(
        hospital_code="HOSP-M4-A",
        name="Alpha Hospital",
        address="Vasanth Nagar, Bengaluru",
        contact_information="+91-80-2222-5555",
        latitude=12.9890,
        longitude=77.5900,
        general_beds_available=6,
        icu_beds_available=2,
        trauma_capacity_available=1,
        facilities=["TRAUMA"],
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=utc_now(),
    )
    hosp_b = Hospital(
        hospital_code="HOSP-M4-B",
        name="Beta Medical",
        address="Marathahalli, Bengaluru",
        contact_information="+91-80-2222-6666",
        latitude=12.9592,
        longitude=77.6974,
        general_beds_available=9,
        icu_beds_available=3,
        trauma_capacity_available=2,
        facilities=["TRAUMA", "ICU"],
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=utc_now(),
    )
    db_session.add_all([hosp_a, hosp_b])
    db_session.flush()

    amb_staff, _ = _make_user(db_session, "Ambulance Staff")
    amb = Ambulance(
        registration_number="KA-01-HO-1",
        ambulance_code="AMB-HO-1",
        vehicle_type="ALS",
        latitude=12.9716,
        longitude=77.5946,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        assigned_staff_user_id=amb_staff.id,
        last_location_at=utc_now(),
    )
    db_session.add(amb)
    db_session.commit()
    amb_staff.ambulance_id = amb.id
    db_session.commit()

    amb_hdrs = make_auth_headers(
        role="Ambulance Staff",
        sub=str(amb_staff.id),
        email=amb_staff.email,
        ambulance_id=amb.id,
        credential_id=amb.registration_number,
    )
    _, hs_a_hdrs = _make_user(db_session, "Hospital Staff", hospital_id=hosp_a.id, credential_id=hosp_a.hospital_code)
    _, hs_b_hdrs = _make_user(db_session, "Hospital Staff", hospital_id=hosp_b.id, credential_id=hosp_b.hospital_code)

    inc = _create_dispatch_approved_incident(client, cit_hdrs, admin_hdrs)
    dsp = client.post(
        "/api/v1/dispatch/approve",
        headers=admin_hdrs,
        json={"incident_id": inc["id"], "ambulance_id": amb.id, "hospital_id": hosp_a.id},
    )
    assert dsp.status_code == 201
    em_id = dsp.json()["assignment"]["emergency_id"]

    # Ownership check: Hospital B cannot view or act on Hospital A's case
    assert client.get(f"/api/v1/emergencies/incoming?hospital_id={hosp_a.id}", headers=hs_b_hdrs).status_code == 403
    assert client.post(f"/api/v1/emergencies/{em_id}/hospital-accept", json={}, headers=hs_b_hdrs).status_code == 403
    assert client.post(f"/api/v1/emergencies/{em_id}/handover", json={}, headers=hs_b_hdrs).status_code == 403

    # Hospital A sees incoming case, Ambulance Staff sees my-missions
    incoming_a = client.get("/api/v1/emergencies/incoming", headers=hs_a_hdrs)
    assert incoming_a.status_code == 200
    assert incoming_a.json()["total"] == 1
    missions_amb = client.get("/api/v1/emergencies/my-missions", headers=amb_hdrs)
    assert missions_amb.status_code == 200
    assert missions_amb.json()["total"] == 1

    # Short reject reason rejected cleanly with 422
    assert client.post(f"/api/v1/emergencies/{em_id}/hospital-reject", json={"reason": "no"}, headers=hs_a_hdrs).status_code == 422

    # Hospital A rejects with mandatory reason -> preserves active mission & ambulance, clears hospital_id
    rej = client.post(
        f"/api/v1/emergencies/{em_id}/hospital-reject",
        json={"reason": "Trauma bay temporarily full with mass casualty intake"},
        headers=hs_a_hdrs,
    )
    assert rej.status_code == 200
    assert rej.json()["hospital_acceptance_status"] == "REJECTED"
    assert rej.json()["hospital"] is None
    assert rej.json()["emergency_status"] not in {"COMPLETED", "CANCELLED"}
    db_session.refresh(amb)
    assert amb.status == "ASSIGNED"

    # Admin re-routes emergency to Hospital B via /api/emergencies/{id}/assign-hospital
    reroute = client.post(
        f"/api/emergencies/{em_id}/assign-hospital",
        headers=admin_hdrs,
        json={"hospital_id": hosp_b.id},
    )
    assert reroute.status_code == 200

    # Handover must FAIL while PENDING_ACCEPTANCE
    assert client.post(f"/api/v1/emergencies/{em_id}/handover", json={}, headers=hs_b_hdrs).status_code == 409

    # Hospital B explicitly accepts
    acc = client.post(
        f"/api/v1/emergencies/{em_id}/hospital-accept",
        json={"notes": "Trauma bay 2 cleared for incoming unit"},
        headers=hs_b_hdrs,
    )
    assert acc.status_code == 200
    assert acc.json()["hospital_acceptance_status"] == "ACCEPTED"

    # Handover still BLOCKED until ambulance reaches AT_HOSPITAL
    assert client.post(f"/api/v1/emergencies/{em_id}/handover", json={}, headers=hs_b_hdrs).status_code == 409

    # Ambulance advances step-by-step up to AT_HOSPITAL
    for step_status in ("EN_ROUTE", "AT_SCENE", "TRANSPORTING", "AT_HOSPITAL"):
        up = client.patch(
            f"/api/v1/ambulances/{amb.id}/status",
            headers=amb_hdrs,
            json={"status": step_status},
        )
        assert up.status_code == 200

    # Arrival does NOT auto-complete emergency or free unit
    em_now = db_session.query(Emergency).filter(Emergency.id == em_id).first()
    assert em_now.status != "COMPLETED"

    # Explicit Hospital B handover completes mission, resolves incident, frees unit
    ho = client.post(
        f"/api/v1/emergencies/{em_id}/handover",
        json={"notes": "Patient transferred to trauma team in stable vitals"},
        headers=hs_b_hdrs,
    )
    assert ho.status_code == 200
    ho_data = ho.json()
    assert ho_data["emergency_status"] == "COMPLETED"
    assert ho_data["hospital_acceptance_status"] == "HANDED_OVER"
    assert ho_data["incident"]["status"] == "RESOLVED"

    db_session.refresh(amb)
    assert amb.status == "AVAILABLE"
    audit_actions = {row.action for row in db_session.query(AuditLog).all()}
    assert {"HOSPITAL_PATIENT_REJECTED", "HOSPITAL_PATIENT_ACCEPTED", "PATIENT_HANDOVER_CONFIRMED"}.issubset(audit_actions)


def test_analytics_summary_real_metrics_and_empty_db(client: TestClient, db_session: Session):
    _, admin_hdrs = _make_user(db_session, "Administrator")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")
    _, amb_hdrs = _make_user(db_session, "Ambulance Staff")

    assert client.get("/api/v1/analytics/summary", headers=cit_hdrs).status_code == 403
    assert client.get("/api/v1/analytics/summary", headers=amb_hdrs).status_code == 403

    # Empty state returns exact zeroes and None (never fabricated SLA timings)
    empty = client.get("/api/v1/analytics/summary", headers=admin_hdrs)
    assert empty.status_code == 200
    ed = empty.json()
    assert ed["incidents"]["total"] == 0
    assert ed["has_sufficient_data"] is False
    assert ed["timing_metrics"]["avg_verification_minutes"]["average_minutes"] is None
    assert ed["timing_metrics"]["avg_verification_minutes"]["sample_size"] == 0

    # Seed verified/resolved incidents and check SQL metrics accuracy
    now = utc_now()
    hosp = Hospital(
        hospital_code="HOSP-ANA-1",
        name="Analytics Metro Hospital",
        address="MG Road, Bengaluru",
        contact_information="+91-80-2222-7777",
        latitude=12.97,
        longitude=77.60,
        general_beds_available=11,
        icu_beds_available=4,
        trauma_capacity_available=3,
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
        capacity_updated_at=now,
    )
    amb = Ambulance(
        registration_number="KA-01-ANA-1",
        ambulance_code="AMB-ANA-1",
        vehicle_type="ALS",
        latitude=12.97,
        longitude=77.60,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=now,
    )
    inc1 = Incident(
        reference_code="INC-ANA-1",
        source="CITIZEN_REPORT",
        category="ROAD_CRASH",
        severity="HIGH",
        description="Crash 1",
        latitude=12.97,
        longitude=77.60,
        status="RESOLVED",
        created_at=now - timedelta(minutes=30),
        verified_at=now - timedelta(minutes=26),
        dispatch_approved_at=now - timedelta(minutes=22),
        resolved_at=now - timedelta(minutes=5),
    )
    inc2 = Incident(
        reference_code="INC-ANA-2",
        source="ML_ADVISORY",
        category="MEDICAL_EMERGENCY",
        severity="CRITICAL",
        description="False alarm rejected",
        latitude=12.98,
        longitude=77.61,
        status="REJECTED",
        created_at=now - timedelta(minutes=15),
    )
    db_session.add_all([hosp, amb, inc1, inc2])
    db_session.commit()

    pop = client.get("/api/v1/analytics/summary", headers=admin_hdrs)
    assert pop.status_code == 200
    pd = pop.json()
    assert pd["has_sufficient_data"] is True
    assert pd["incidents"]["total"] == 2
    assert pd["incidents"]["resolved_count"] == 1
    assert pd["incidents"]["rejected_count"] == 1
    assert pd["hospitals"]["general_beds_available"] == 11
    assert pd["hospitals"]["icu_beds_available"] == 4
    assert pd["timing_metrics"]["avg_verification_minutes"]["sample_size"] == 1
    assert pd["timing_metrics"]["avg_verification_minutes"]["average_minutes"] == 4.0
    assert pd["timing_metrics"]["avg_dispatch_approval_delay_minutes"]["average_minutes"] == 4.0
    assert pd["timing_metrics"]["avg_resolution_minutes"]["average_minutes"] == 25.0


def test_audit_filters_and_csv_pdf_report_exports(client: TestClient, db_session: Session):
    admin_u, admin_hdrs = _make_user(db_session, "Administrator")
    cit_u, cit_hdrs = _make_user(db_session, "Public Citizen")
    _create_dispatch_approved_incident(client, cit_hdrs, admin_hdrs)

    # RBAC on report exports
    assert client.get("/api/v1/reports/export?report_type=audits&format=csv", headers=cit_hdrs).status_code == 403
    assert client.get("/api/v1/reports/export?report_type=summary&format=pdf", headers=cit_hdrs).status_code == 403

    # Audit search + actor_id filters
    aud_by_actor = client.get(f"/api/v1/audits?actor_id={admin_u.id}", headers=admin_hdrs)
    assert aud_by_actor.status_code == 200
    assert aud_by_actor.json()["total"] >= 2

    aud_search = client.get("/api/v1/audits?search=INCIDENT_VERIFIED", headers=admin_hdrs)
    assert aud_search.status_code == 200
    assert aud_search.json()["total"] >= 1

    # CSV exports include metadata headers, respect filters, and redact actor_email
    for rtype in ("audits", "incidents", "summary"):
        csv_resp = client.get(f"/api/v1/reports/export?report_type={rtype}&format=csv", headers=admin_hdrs)
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers["content-type"]
        text = csv_resp.content.decode("utf-8")
        assert "# SERN Operational Report Export" in text
        assert cit_u.email not in text
        assert admin_u.email not in text

        pdf_resp = client.get(f"/api/v1/reports/export?report_type={rtype}&format=pdf", headers=admin_hdrs)
        assert pdf_resp.status_code == 200
        assert pdf_resp.headers["content-type"] == "application/pdf"
        assert pdf_resp.content.startswith(b"%PDF")


def test_notifications_v1_strict_role_scoping(client: TestClient, db_session: Session):
    _, admin_hdrs = _make_user(db_session, "Administrator")
    cit1, cit1_hdrs = _make_user(db_session, "Public Citizen")
    cit2, cit2_hdrs = _make_user(db_session, "Public Citizen")

    hosp1 = Hospital(
        hospital_code="H-N1",
        name="Notif Hosp 1",
        address="Koramangala, Bengaluru",
        contact_information="+91-80-2222-8888",
        latitude=12.97,
        longitude=77.60,
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
    )
    hosp2 = Hospital(
        hospital_code="H-N2",
        name="Notif Hosp 2",
        address="Whitefield, Bengaluru",
        contact_information="+91-80-2222-9999",
        latitude=12.98,
        longitude=77.61,
        availability_status="OPEN",
        approval_status="APPROVED",
        is_active=True,
    )
    amb = Ambulance(registration_number="KA-01-NOTIF", ambulance_code="AMB-NOTIF", vehicle_type="ALS", latitude=12.97, longitude=77.60, status="AVAILABLE", is_active=True, approval_status="APPROVED")
    db_session.add_all([hosp1, hosp2, amb])
    db_session.commit()

    _, hs1_hdrs = _make_user(db_session, "Hospital Staff", hospital_id=hosp1.id, credential_id=hosp1.hospital_code)
    _, hs2_hdrs = _make_user(db_session, "Hospital Staff", hospital_id=hosp2.id, credential_id=hosp2.hospital_code)
    _, amb_hdrs = _make_user(db_session, "Ambulance Staff", ambulance_id=amb.id, credential_id=amb.registration_number)

    inc1 = _create_dispatch_approved_incident(client, cit1_hdrs, admin_hdrs)
    client.post(
        "/api/v1/dispatch/approve",
        headers=admin_hdrs,
        json={"incident_id": inc1["id"], "ambulance_id": amb.id, "hospital_id": hosp1.id},
    )

    assert client.get("/api/v1/notifications", headers=cit1_hdrs).json()["total"] >= 1
    assert client.get("/api/v1/notifications", headers=cit2_hdrs).json()["total"] == 0
    assert client.get("/api/v1/notifications", headers=hs1_hdrs).json()["total"] >= 1
    assert client.get("/api/v1/notifications", headers=hs2_hdrs).json()["total"] == 0
    assert client.get("/api/v1/notifications", headers=amb_hdrs).json()["total"] >= 1
    assert client.get("/api/v1/notifications", headers=admin_hdrs).json()["total"] >= 3


def test_alembic_0005_hospital_handover_round_trip(tmp_path):
    db_file = tmp_path / "m4_migration.db"
    db_url = "sqlite:///" + str(db_file).replace("\\", "/")
    alembic_ini = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))

    for args in (
        ["upgrade", "head"],
        ["downgrade", "0004_m3_ambulance_is_active"],
        ["upgrade", "head"],
    ):
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", alembic_ini, "-x", f"db_url={db_url}", *args],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{args} failed: {res.stdout}\n{res.stderr}"

    conn = sqlite3.connect(str(db_file))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(emergencies)").fetchall()}
    conn.close()
    assert {
        "hospital_acceptance_status",
        "hospital_acceptance_notes",
        "hospital_responded_by_user_id",
        "hospital_responded_at",
        "handover_confirmed_by_user_id",
        "handover_at",
        "handover_notes",
    }.issubset(cols)


def test_ieee_analytics_statistics_rejected_exclusion_and_utc_filtering(client: TestClient, db_session: Session):
    from datetime import datetime
    from urllib.parse import quote
    from app.services.analytics_service import _compute_timing_stats

    # 1. Statistical helper edge cases: n=0, n=1, n=4
    s0 = _compute_timing_stats([], "empty")
    assert s0["sample_size"] == 0 and s0["average_minutes"] is None and s0["median_minutes"] is None
    assert s0["std_dev_minutes"] is None and s0["iqr_minutes"] is None

    s1 = _compute_timing_stats([7.5], "single")
    assert s1["sample_size"] == 1 and s1["average_minutes"] == 7.5 and s1["median_minutes"] == 7.5
    assert s1["std_dev_minutes"] is None and s1["q1_minutes"] == 7.5 and s1["q3_minutes"] == 7.5 and s1["iqr_minutes"] == 0.0

    s4 = _compute_timing_stats([2.0, 4.0, 6.0, 12.0], "multi")
    assert s4["sample_size"] == 4 and s4["average_minutes"] == 6.0 and s4["median_minutes"] == 5.0
    assert s4["std_dev_minutes"] is not None and s4["iqr_minutes"] > 0

    _, admin_hdrs = _make_user(db_session, "Administrator")
    base = datetime(2026, 12, 10, 10, 0, 0)

    # 2. Resolved incidents (2 valid + 1 negative-duration anomaly that must be excluded from timing)
    res_1 = Incident(
        reference_code="INC-RES-1",
        source="CITIZEN_REPORT",
        category="ROAD_CRASH",
        severity="HIGH",
        description="Resolved 1",
        latitude=12.97,
        longitude=77.60,
        status="RESOLVED",
        created_at=base,
        verified_at=base + timedelta(minutes=2),
        dispatch_approved_at=base + timedelta(minutes=4),
        resolved_at=base + timedelta(minutes=20),
    )
    res_2 = Incident(
        reference_code="INC-RES-2",
        source="CITIZEN_REPORT",
        category="ROAD_CRASH",
        severity="MODERATE",
        description="Resolved 2",
        latitude=12.97,
        longitude=77.60,
        status="RESOLVED",
        created_at=base + timedelta(minutes=10),
        verified_at=base + timedelta(minutes=16),
        dispatch_approved_at=base + timedelta(minutes=22),
        resolved_at=base + timedelta(minutes=50),
    )
    neg_anom = Incident(
        reference_code="INC-NEG-1",
        source="CITIZEN_REPORT",
        category="OTHER",
        severity="LOW",
        description="Negative duration excluded",
        latitude=12.97,
        longitude=77.60,
        status="RESOLVED",
        created_at=base + timedelta(minutes=30),
        verified_at=base + timedelta(minutes=25),
        resolved_at=base + timedelta(minutes=20),
    )
    # Rejected incident with verified_at/resolved_at=1 min -> MUST NOT pollute resolved or verified timing
    rej = Incident(
        reference_code="INC-REJ-1",
        source="CITIZEN_REPORT",
        category="OTHER",
        severity="LOW",
        description="Spam rejected",
        latitude=12.97,
        longitude=77.60,
        status="REJECTED",
        created_at=base + timedelta(minutes=5),
        verified_at=base + timedelta(minutes=6),
        resolved_at=base + timedelta(minutes=6),
    )
    # Legacy SIMULATED incident -> MUST be excluded from operational metrics
    sim_legacy = Incident(
        reference_code="INC-SIM-OLD",
        source="SIMULATED",
        category="ROAD_CRASH",
        severity="CRITICAL",
        description="Legacy simulated",
        latitude=12.97,
        longitude=77.60,
        status="RESOLVED",
        created_at=base + timedelta(minutes=1),
        verified_at=base + timedelta(minutes=2),
        resolved_at=base + timedelta(minutes=3),
    )
    db_session.add_all([res_1, res_2, neg_anom, rej, sim_legacy])
    db_session.commit()

    # Query with timezone-aware +05:30 bounds covering base (10:00 UTC == 15:30 +05:30)
    start_ist = quote("2026-12-10T15:00:00+05:30")
    end_ist = quote("2026-12-10T17:00:00+05:30")
    resp = client.get(f"/api/v1/analytics/summary?start_date={start_ist}&end_date={end_ist}", headers=admin_hdrs)
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # Legacy SIMULATED excluded (4 operational incidents, 1 simulated excluded)
    assert data["incidents"]["total"] == 4
    assert data["dataset_integrity"]["legacy_simulated_incidents_excluded"] == 1
    assert data["filters"]["timezone"] == "UTC"

    tm = data["timing_metrics"]
    # Verification (VERIFIED/RESOLVED only, negative excluded): 2 min and 6 min -> mean=4.0, median=4.0, n=2
    assert tm["avg_verification_minutes"]["sample_size"] == 2
    assert tm["avg_verification_minutes"]["average_minutes"] == 4.0
    assert tm["avg_verification_minutes"]["median_minutes"] == 4.0

    # Rejected decision time: 1 min -> n=1
    assert tm["avg_rejected_decision_minutes"]["sample_size"] == 1
    assert tm["avg_rejected_decision_minutes"]["average_minutes"] == 1.0

    # Resolution time (RESOLVED only, REJECTED 1m & negative excluded): 20 min and 40 min -> mean=30.0, median=30.0, n=2
    assert tm["avg_resolution_minutes"]["sample_size"] == 2
    assert tm["avg_resolution_minutes"]["average_minutes"] == 30.0
    assert tm["avg_resolution_minutes"]["median_minutes"] == 30.0

    # Non-mutating dispatch simulate does not alter operational counts
    sim_resp = client.post(
        "/api/v1/dispatch/simulate",
        json={"incident_id": res_1.id, "optimization": "FASTEST"},
        headers=admin_hdrs,
    )
    assert sim_resp.status_code == 200

    # CSV and PDF summary exports include statistical columns, unit, UTC, and simulated exclusion
    csv_res = client.get(f"/api/v1/reports/export?report_type=summary&format=csv&start_date={start_ist}&end_date={end_ist}", headers=admin_hdrs)
    assert csv_res.status_code == 200
    csv_text = csv_res.text
    assert "minutes" in csv_text
    assert "median" in csv_text and "iqr" in csv_text
    assert "legacy_simulated_incidents_excluded,1" in csv_text

    pdf_res = client.get(f"/api/v1/reports/export?report_type=summary&format=pdf&start_date={start_ist}&end_date={end_ist}", headers=admin_hdrs)
    assert pdf_res.status_code == 200
    assert pdf_res.content[:4] == b"%PDF"
