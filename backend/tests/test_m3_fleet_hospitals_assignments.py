from datetime import timedelta
import os
import sqlite3
import subprocess
import sys
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import settings
from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.hospital import Hospital
from app.models.hospital_capacity_history import HospitalCapacityHistory
from app.models.notification import Notification
from app.models.user import User
from app.routes.auth import hash_password
from app.utils.datetime_utils import utc_now
from tests.conftest import make_auth_headers


def _make_user(db: Session, role: str, *, credential_id=None, ambulance_id=None, hospital_id=None):
    slug = role.lower().replace(" ", "_")
    user = User(
        name=f"M3 {role}",
        email=f"{slug}_{uuid.uuid4().hex[:8]}@test.sern.local",
        password_hash=hash_password("M3TestPass!2026"),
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


def _create_dispatch_approved_incident(client: TestClient, citizen_hdrs, admin_hdrs, desc: str = "Highway injury crash") -> dict:
    inc = client.post(
        "/api/v1/incidents",
        headers=citizen_hdrs,
        json={
            "category": "ROAD_CRASH",
            "severity": "HIGH",
            "description": desc,
            "latitude": 12.9716,
            "longitude": 77.5946,
            "address_label": "MG Road, Bengaluru",
        },
    ).json()
    inc_id = inc["id"]
    assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={"reason": "Verified"}, headers=admin_hdrs).status_code == 200
    approved = client.post(
        f"/api/v1/incidents/{inc_id}/approve-dispatch",
        json={"reason": "Approved for unit dispatch"},
        headers=admin_hdrs,
    )
    assert approved.status_code == 200
    return approved.json()


def test_admin_ambulance_crud_approval_deactivation_and_staff_binding(
    client: TestClient, db_session: Session
):
    _, admin_hdrs = _make_user(db_session, "Administrator", credential_id="ADMIN-HQ-2026")
    amb_staff, _ = _make_user(db_session, "Ambulance Staff")
    cit_user, cit_hdrs = _make_user(db_session, "Public Citizen")

    # Register unit without fabricated GPS timestamp -> UNREPORTED / stale
    reg_resp = client.post(
        "/api/v1/ambulances",
        headers=admin_hdrs,
        json={
            "registration_number": "KA-01-M3-101",
            "ambulance_code": "AMB-M3-101",
            "vehicle_type": "ALS",
            "latitude": 12.975,
            "longitude": 77.605,
        },
    )
    assert reg_resp.status_code == 201
    unit = reg_resp.json()
    assert unit["ambulance_code"] == "AMB-M3-101"
    assert unit["approval_status"] == "APPROVED"
    assert unit["is_active"] is True
    assert unit["status"] == "AVAILABLE"
    assert unit["location_freshness"] == "UNREPORTED"
    assert unit["is_location_stale"] is True

    # Duplicate code / registration rejected 409
    assert (
        client.post(
            "/api/v1/ambulances",
            headers=admin_hdrs,
            json={
                "registration_number": "KA-01-M3-101",
                "ambulance_code": "AMB-M3-999",
                "latitude": 12.97,
                "longitude": 77.60,
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/ambulances",
            headers=admin_hdrs,
            json={
                "registration_number": "KA-01-M3-999",
                "ambulance_code": "AMB-M3-101",
                "latitude": 12.97,
                "longitude": 77.60,
            },
        ).status_code
        == 409
    )

    # Assigning non-Ambulance Staff fails 400
    assert (
        client.post(
            f"/api/v1/ambulances/{unit['id']}/assign-staff",
            headers=admin_hdrs,
            json={"user_id": cit_user.id},
        ).status_code
        == 400
    )

    # Assign Ambulance Staff cleanly
    bind_resp = client.post(
        f"/api/v1/ambulances/{unit['id']}/assign-staff",
        headers=admin_hdrs,
        json={"user_id": amb_staff.id},
    )
    assert bind_resp.status_code == 200
    assert bind_resp.json()["assigned_staff"]["email"] == amb_staff.email

    # Rejection requires explicit notes and marks OUT_OF_SERVICE
    assert (
        client.patch(
            f"/api/v1/ambulances/{unit['id']}/approval",
            headers=admin_hdrs,
            json={"approval_status": "REJECTED", "notes": " "},
        ).status_code
        == 400
    )
    rej = client.patch(
        f"/api/v1/ambulances/{unit['id']}/approval",
        headers=admin_hdrs,
        json={"approval_status": "REJECTED", "notes": "Failed quarterly equipment audit"},
    )
    assert rej.status_code == 200
    assert rej.json()["approval_status"] == "REJECTED"
    assert rej.json()["status"] == "OUT_OF_SERVICE"

    # Cannot mark rejected unit Available
    assert (
        client.patch(
            f"/api/v1/ambulances/{unit['id']}/status",
            headers=admin_hdrs,
            json={"status": "Available"},
        ).status_code
        == 409
    )

    # Approve again, then test deactivate/reactivate & citizen/unauth RBAC
    assert (
        client.patch(
            f"/api/v1/ambulances/{unit['id']}/approval",
            headers=admin_hdrs,
            json={"approval_status": "APPROVED", "notes": "Cleared re-inspection"},
        ).status_code
        == 200
    )
    deact = client.patch(
        f"/api/v1/ambulances/{unit['id']}",
        headers=admin_hdrs,
        json={"is_active": False, "vehicle_type": "ICU_MOBILE"},
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False
    assert deact.json()["status"] == "OUT_OF_SERVICE"
    assert deact.json()["vehicle_type"] == "ICU_MOBILE"

    # Cannot report location for inactive ambulance
    assert (
        client.patch(
            f"/api/v1/ambulances/{unit['id']}/location",
            headers=admin_hdrs,
            json={"latitude": 12.97, "longitude": 77.61},
        ).status_code
        == 409
    )

    assert client.get("/api/v1/ambulances").status_code == 401
    assert client.get("/api/v1/ambulances", headers=cit_hdrs).status_code == 403


def test_ambulance_staff_isolation_location_staleness_and_status_state_machine(
    client: TestClient, db_session: Session, monkeypatch
):
    _, admin_hdrs = _make_user(db_session, "Administrator", credential_id="ADMIN-HQ-2026")
    _, hosp_hdrs = _make_user(db_session, "Hospital Staff", credential_id="HOSP-BLR-01")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")

    u1 = client.post(
        "/api/v1/ambulances",
        headers=admin_hdrs,
        json={"registration_number": "KA-UNIT-A", "ambulance_code": "AMB-A", "latitude": 12.97, "longitude": 77.60},
    ).json()
    u2 = client.post(
        "/api/v1/ambulances",
        headers=admin_hdrs,
        json={"registration_number": "KA-UNIT-B", "ambulance_code": "AMB-B", "latitude": 12.98, "longitude": 77.61},
    ).json()

    staff_a, staff_a_hdrs = _make_user(db_session, "Ambulance Staff", ambulance_id=u1["id"], credential_id="KA-UNIT-A")
    client.post(f"/api/v1/ambulances/{u1['id']}/assign-staff", headers=admin_hdrs, json={"user_id": staff_a.id})

    # Hospital Staff denied from private ambulance fleet APIs
    assert client.get("/api/v1/ambulances", headers=hosp_hdrs).status_code == 403
    assert client.get(f"/api/v1/ambulances/{u1['id']}", headers=hosp_hdrs).status_code == 403

    # Staff A sees ONLY Unit A and gets 403 on Unit B
    listed = client.get("/api/v1/ambulances", headers=staff_a_hdrs).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == u1["id"]
    assert client.get(f"/api/v1/ambulances/{u2['id']}", headers=staff_a_hdrs).status_code == 403
    assert client.patch(f"/api/v1/ambulances/{u2['id']}/location", headers=staff_a_hdrs, json={"latitude": 12.9, "longitude": 77.6}).status_code == 403
    assert client.patch(f"/api/v1/ambulances/{u2['id']}/status", headers=staff_a_hdrs, json={"status": "On Hold"}).status_code == 403

    # Unassigned Staff A: Available <-> On Hold permitted; Out of Service / En Route rejected
    assert client.patch(f"/api/v1/ambulances/{u1['id']}/status", headers=staff_a_hdrs, json={"status": "On Hold"}).json()["status"] == "ON_HOLD"
    assert client.patch(f"/api/v1/ambulances/{u1['id']}/status", headers=staff_a_hdrs, json={"status": "Out of Service"}).status_code == 403
    assert client.patch(f"/api/v1/ambulances/{u1['id']}/status", headers=staff_a_hdrs, json={"status": "En Route"}).status_code == 409
    assert client.patch(f"/api/v1/ambulances/{u1['id']}/status", headers=staff_a_hdrs, json={"status": "Available"}).status_code == 200

    # Timestamped location update marks freshness CURRENT and never infers status arrival
    loc_resp = client.patch(
        f"/api/v1/ambulances/{u1['id']}/location",
        headers=staff_a_hdrs,
        json={"latitude": 12.9716, "longitude": 77.5946},
    )
    assert loc_resp.status_code == 200
    assert loc_resp.json()["location_freshness"] == "CURRENT"
    assert loc_resp.json()["is_location_stale"] is False
    assert loc_resp.json()["status"] == "AVAILABLE"

    # Backdate last_location_at past staleness window -> STALE
    monkeypatch.setattr(settings, "LOCATION_STALE_MINUTES", 15)
    amb_row = db_session.query(Ambulance).filter(Ambulance.id == u1["id"]).first()
    amb_row.last_location_at = utc_now() - timedelta(minutes=25)
    db_session.commit()
    stale_check = client.get(f"/api/v1/ambulances/{u1['id']}", headers=staff_a_hdrs).json()
    assert stale_check["location_freshness"] == "STALE"
    assert stale_check["is_location_stale"] is True


def test_hospital_crud_isolation_capacity_validation_history_and_staleness(
    client: TestClient, db_session: Session, monkeypatch
):
    _, admin_hdrs = _make_user(db_session, "Administrator", credential_id="ADMIN-HQ-2026")
    _, amb_hdrs = _make_user(db_session, "Ambulance Staff", credential_id="KA-01-EM-1080")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")

    h1 = client.post(
        "/api/v1/hospitals",
        headers=admin_hdrs,
        json={
            "hospital_code": "HOSP-M3-01",
            "name": "Metro Trauma Hospital",
            "address": "10 Residency Rd, Bengaluru",
            "latitude": 12.970,
            "longitude": 77.600,
            "contact_information": "+91-80-11112222",
            "facilities": ["emergency", "trauma", "icu"],
        },
    )
    assert h1.status_code == 201
    hosp1 = h1.json()
    assert hosp1["capacity_freshness"] == "UNREPORTED"
    assert hosp1["is_capacity_stale"] is True
    assert hosp1["facilities"] == ["EMERGENCY", "TRAUMA", "ICU"]

    h2 = client.post(
        "/api/v1/hospitals",
        headers=admin_hdrs,
        json={
            "hospital_code": "HOSP-M3-02",
            "name": "East General Hospital",
            "address": "22 Old Airport Rd, Bengaluru",
            "latitude": 12.960,
            "longitude": 77.650,
            "contact_information": "+91-80-33334444",
        },
    ).json()

    _, hs1_hdrs = _make_user(db_session, "Hospital Staff", hospital_id=hosp1["id"], credential_id="HOSP-M3-01")

    # Role boundaries
    assert client.get("/api/v1/hospitals").status_code == 401
    assert client.get("/api/v1/hospitals", headers=amb_hdrs).status_code == 403
    assert client.get("/api/v1/hospitals", headers=cit_hdrs).status_code == 403

    # Hospital Staff 1 accesses ONLY Hospital 1; denied on Hospital 2 (detail, capacity, history)
    hs_list = client.get("/api/v1/hospitals", headers=hs1_hdrs).json()
    assert hs_list["total"] == 1
    assert hs_list["items"][0]["id"] == hosp1["id"]
    assert client.get(f"/api/v1/hospitals/{h2['id']}", headers=hs1_hdrs).status_code == 403
    assert client.get(f"/api/v1/hospitals/{h2['id']}/capacity-history", headers=hs1_hdrs).status_code == 403
    assert (
        client.patch(
            f"/api/v1/hospitals/{h2['id']}/capacity",
            headers=hs1_hdrs,
            json={
                "general_beds_total": 10,
                "general_beds_available": 5,
                "icu_beds_total": 4,
                "icu_beds_available": 2,
                "trauma_capacity_total": 2,
                "trauma_capacity_available": 1,
                "availability_status": "OPEN",
            },
        ).status_code
        == 403
    )

    # Negative or over-capacity values rejected 422
    for bad_payload in (
        {"general_beds_total": -1, "general_beds_available": 0, "icu_beds_total": 2, "icu_beds_available": 1, "trauma_capacity_total": 2, "trauma_capacity_available": 1, "availability_status": "OPEN"},
        {"general_beds_total": 10, "general_beds_available": 12, "icu_beds_total": 2, "icu_beds_available": 1, "trauma_capacity_total": 2, "trauma_capacity_available": 1, "availability_status": "OPEN"},
        {"general_beds_total": 10, "general_beds_available": 5, "icu_beds_total": 2, "icu_beds_available": 3, "trauma_capacity_total": 2, "trauma_capacity_available": 1, "availability_status": "OPEN"},
        {"general_beds_total": 10, "general_beds_available": 5, "icu_beds_total": 2, "icu_beds_available": 1, "trauma_capacity_total": 2, "trauma_capacity_available": 5, "availability_status": "OPEN"},
        {"general_beds_total": 10, "general_beds_available": 5, "icu_beds_total": 2, "icu_beds_available": 1, "trauma_capacity_total": 2, "trauma_capacity_available": 1, "availability_status": "UNKNOWN"},
    ):
        assert client.patch(f"/api/v1/hospitals/{hosp1['id']}/capacity", headers=hs1_hdrs, json=bad_payload).status_code == 422

    # Valid capacity updates recorded in history with CURRENT freshness
    cap_resp = client.patch(
        f"/api/v1/hospitals/{hosp1['id']}/capacity",
        headers=hs1_hdrs,
        json={
            "general_beds_total": 50,
            "general_beds_available": 18,
            "icu_beds_total": 12,
            "icu_beds_available": 4,
            "trauma_capacity_total": 6,
            "trauma_capacity_available": 2,
            "availability_status": "OPEN",
            "note": "Night shift handover count",
        },
    )
    assert cap_resp.status_code == 200
    assert cap_resp.json()["capacity_freshness"] == "CURRENT"
    assert cap_resp.json()["is_capacity_stale"] is False
    assert cap_resp.json()["icu_beds_available"] == 4

    hist = client.get(f"/api/v1/hospitals/{hosp1['id']}/capacity-history", headers=hs1_hdrs).json()
    assert hist["total"] == 1
    assert hist["items"][0]["trauma_capacity_available"] == 2
    assert db_session.query(HospitalCapacityHistory).filter(HospitalCapacityHistory.hospital_id == hosp1["id"]).count() == 1

    # Backdated capacity_updated_at -> flagged STALE rather than current
    monkeypatch.setattr(settings, "CAPACITY_STALE_MINUTES", 60)
    hosp_row = db_session.query(Hospital).filter(Hospital.id == hosp1["id"]).first()
    hosp_row.capacity_updated_at = utc_now() - timedelta(minutes=90)
    db_session.commit()
    stale_view = client.get(f"/api/v1/hospitals/{hosp1['id']}", headers=hs1_hdrs).json()
    assert stale_view["capacity_freshness"] == "STALE"
    assert stale_view["is_capacity_stale"] is True


def test_assignment_integration_eligibility_double_booking_guard_and_mission_sync(
    client: TestClient, db_session: Session
):
    _, admin_hdrs = _make_user(db_session, "Administrator", credential_id="ADMIN-HQ-2026")
    _, cit_hdrs = _make_user(db_session, "Public Citizen")

    # Setup ambulances: 1 valid active approved, 1 inactive, 1 rejected
    amb_ok = client.post(
        "/api/v1/ambulances",
        headers=admin_hdrs,
        json={"registration_number": "KA-DISP-01", "ambulance_code": "AMB-DISP-01", "latitude": 12.97, "longitude": 77.60},
    ).json()
    amb_inactive = client.post(
        "/api/v1/ambulances",
        headers=admin_hdrs,
        json={"registration_number": "KA-DISP-02", "ambulance_code": "AMB-DISP-02", "latitude": 12.97, "longitude": 77.60, "is_active": False},
    ).json()
    amb_rejected = client.post(
        "/api/v1/ambulances",
        headers=admin_hdrs,
        json={"registration_number": "KA-DISP-03", "ambulance_code": "AMB-DISP-03", "latitude": 12.97, "longitude": 77.60},
    ).json()
    client.patch(
        f"/api/v1/ambulances/{amb_rejected['id']}/approval",
        headers=admin_hdrs,
        json={"approval_status": "REJECTED", "notes": "Maintenance fault"},
    )

    amb_staff, amb_staff_hdrs = _make_user(db_session, "Ambulance Staff", ambulance_id=amb_ok["id"], credential_id="KA-DISP-01")
    client.post(f"/api/v1/ambulances/{amb_ok['id']}/assign-staff", headers=admin_hdrs, json={"user_id": amb_staff.id})

    # Setup hospitals: 1 active approved, 1 inactive, 1 rejected, 1 closed
    h_ok = client.post(
        "/api/v1/hospitals",
        headers=admin_hdrs,
        json={"hospital_code": "H-OK", "name": "Approved Hosp", "address": "Addr 1, Bengaluru", "latitude": 12.97, "longitude": 77.60, "contact_information": "108"},
    ).json()
    h_inact = client.post(
        "/api/v1/hospitals",
        headers=admin_hdrs,
        json={"hospital_code": "H-INACT", "name": "Inactive Hosp", "address": "Addr 2, Bengaluru", "latitude": 12.97, "longitude": 77.60, "contact_information": "109", "is_active": False},
    ).json()
    h_rej = client.post(
        "/api/v1/hospitals",
        headers=admin_hdrs,
        json={"hospital_code": "H-REJ", "name": "Rejected Hosp", "address": "Addr 3, Bengaluru", "latitude": 12.97, "longitude": 77.60, "contact_information": "110"},
    ).json()
    client.patch(f"/api/v1/hospitals/{h_rej['id']}/approval", headers=admin_hdrs, json={"approval_status": "REJECTED", "notes": "Not onboarded"})

    _, hs_hdrs = _make_user(db_session, "Hospital Staff", hospital_id=h_ok["id"], credential_id="H-OK")

    # Unverified incident cannot be assigned
    unverified = client.post(
        "/api/v1/incidents",
        headers=cit_hdrs,
        json={"category": "ROAD_CRASH", "severity": "HIGH", "description": "Pending verify incident", "latitude": 12.97, "longitude": 77.60},
    ).json()
    assert (
        client.post(
            f"/api/v1/incidents/{unverified['id']}/assign",
            headers=admin_hdrs,
            json={"ambulance_id": amb_ok["id"], "hospital_id": h_ok["id"]},
        ).status_code
        == 409
    )

    inc1 = _create_dispatch_approved_incident(client, cit_hdrs, admin_hdrs, "First verified emergency")
    inc2 = _create_dispatch_approved_incident(client, cit_hdrs, admin_hdrs, "Second verified emergency")

    # Non-admin cannot execute assignment
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=amb_staff_hdrs, json={"ambulance_id": amb_ok["id"]}).status_code == 403
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=hs_hdrs, json={"ambulance_id": amb_ok["id"]}).status_code == 403
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=cit_hdrs, json={"ambulance_id": amb_ok["id"]}).status_code == 403

    # Inactive / rejected ambulances and hospitals MUST be rejected (409)
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=admin_hdrs, json={"ambulance_id": amb_inactive["id"], "hospital_id": h_ok["id"]}).status_code == 409
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=admin_hdrs, json={"ambulance_id": amb_rejected["id"], "hospital_id": h_ok["id"]}).status_code == 409
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=admin_hdrs, json={"ambulance_id": amb_ok["id"], "hospital_id": h_inact["id"]}).status_code == 409
    assert client.post(f"/api/v1/incidents/{inc1['id']}/assign", headers=admin_hdrs, json={"ambulance_id": amb_ok["id"], "hospital_id": h_rej["id"]}).status_code == 409

    # Valid assignment succeeds and links Incident + Emergency + Assignment + Ambulance + Hospital
    assign_resp = client.post(
        f"/api/v1/incidents/{inc1['id']}/assign",
        headers=admin_hdrs,
        json={"ambulance_id": amb_ok["id"], "hospital_id": h_ok["id"], "notes": "Dispatching closest ALS"},
    )
    assert assign_resp.status_code == 200
    a_data = assign_resp.json()
    assert a_data["incident_id"] == inc1["id"]
    assert a_data["emergency_id"] == inc1["emergency_id"]
    assert a_data["emergency_status"] == "DISPATCHED"
    assert a_data["incident_status"] == "AMBULANCE_ASSIGNED"
    assert a_data["hospital_id"] == h_ok["id"]
    assert len(a_data["warnings"]) == 2  # Neither GPS nor capacity updated yet -> explicit honest warnings

    # Double-booking same ambulance onto inc2 fails 409; re-assigning inc1 also fails 409
    assert client.post(f"/api/v1/incidents/{inc2['id']}/assign", headers=admin_hdrs, json={"ambulance_id": amb_ok["id"], "hospital_id": h_ok["id"]}).status_code == 409
    assert client.post("/api/v1/assignments", headers=admin_hdrs, json={"incident_id": inc2["id"], "ambulance_id": amb_ok["id"]}).status_code == 409

    # Staff cannot deactivate or release assigned ambulance to AVAILABLE / ON_HOLD / OUT_OF_SERVICE
    assert client.patch(f"/api/v1/ambulances/{amb_ok['id']}", headers=admin_hdrs, json={"is_active": False}).status_code == 409
    assert client.patch(f"/api/v1/ambulances/{amb_ok['id']}/status", headers=amb_staff_hdrs, json={"status": "Available"}).status_code == 409
    assert client.patch(f"/api/v1/ambulances/{amb_ok['id']}/status", headers=amb_staff_hdrs, json={"status": "On Hold"}).status_code == 409
    # Cannot skip EN_ROUTE -> TRANSPORTING
    assert client.patch(f"/api/v1/ambulances/{amb_ok['id']}/status", headers=amb_staff_hdrs, json={"status": "Transporting"}).status_code == 409

    # Valid mission sequence: Assigned -> En Route -> At Scene -> Transporting -> At Hospital
    for next_status in ("En Route", "At Scene", "Transporting", "At Hospital"):
        step = client.patch(
            f"/api/v1/ambulances/{amb_ok['id']}/status",
            headers=amb_staff_hdrs,
            json={"status": next_status},
        )
        assert step.status_code == 200

    # Hospital arrival does NOT fabricate handover/completion or reset unit to AVAILABLE
    unit_after = client.get(f"/api/v1/ambulances/{amb_ok['id']}", headers=amb_staff_hdrs).json()
    assert unit_after["status"] == "AT_HOSPITAL"
    assert unit_after["active_assignment"] is not None
    inc_after = client.get(f"/api/v1/incidents/{inc1['id']}", headers=admin_hdrs).json()
    assert inc_after["status"] == "RESPONDING"
    assert inc_after["resolved_at"] is None
    assert client.patch(f"/api/v1/ambulances/{amb_ok['id']}/status", headers=amb_staff_hdrs, json={"status": "Available"}).status_code == 409

    # Notifications recorded for ambulance, hospital, and citizen
    notifs = db_session.query(Notification).filter(Notification.emergency_id == inc1["emergency_id"]).all()
    notif_types = {n.notification_type for n in notifs}
    assert {"AMBULANCE_ASSIGNMENT", "HOSPITAL_ALERT", "INCIDENT_AMBULANCE_ASSIGNED"}.issubset(notif_types)

    # Scoped assignment listing
    assert client.get("/api/v1/assignments", headers=amb_staff_hdrs).json()["total"] == 1
    assert client.get("/api/v1/assignments", headers=hs_hdrs).json()["total"] == 1
    assert client.get("/api/v1/assignments", headers=cit_hdrs).status_code == 403

    # Audit events present for assignment and status transitions
    audit_actions = {
        row["action"]
        for row in client.get("/api/v1/audits?limit=100", headers=admin_hdrs).json()["items"]
    }
    assert {"AMBULANCE_ASSIGNED", "AMBULANCE_STATUS_UPDATED"}.issubset(audit_actions)


def test_alembic_0004_ambulance_is_active_round_trip(tmp_path):
    db_file = tmp_path / "m3_migration.db"
    db_url = "sqlite:///" + str(db_file).replace("\\", "/")
    alembic_ini = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))

    for args in (
        ["upgrade", "head"],
        ["downgrade", "0003_m2_nullable_emergency_accident"],
        ["upgrade", "head"],
    ):
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", alembic_ini, "-x", f"db_url={db_url}", *args],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{args} failed: {res.stdout}\n{res.stderr}"

    conn = sqlite3.connect(str(db_file))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ambulances)").fetchall()}
    conn.close()
    assert "is_active" in cols


def test_concurrent_assignment_safety_prevents_double_booking(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.base import Base
    from app.models.emergency import Emergency
    from app.models.incident import Incident
    from app.services.assignment_service import AssignmentConflictError, AssignmentService

    db_file = tmp_path / "concurrent_assign.db"
    eng = create_engine(
        f"sqlite:///{str(db_file).replace(chr(92), '/')}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(bind=eng)
    LocalSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    seed_db = LocalSession()
    amb = Ambulance(
        registration_number="KA-RACE-01",
        ambulance_code="AMB-RACE-01",
        latitude=12.97,
        longitude=77.60,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    seed_db.add(amb)
    seed_db.flush()

    em1 = Emergency(status="PENDING")
    em2 = Emergency(status="PENDING")
    seed_db.add_all([em1, em2])
    seed_db.flush()

    inc1 = Incident(
        reference_code="INC-RACE-1",
        source="CITIZEN_REPORT",
        category="ROAD_CRASH",
        severity="HIGH",
        description="Race test incident 1",
        latitude=12.97,
        longitude=77.60,
        status="DISPATCH_APPROVED",
        emergency_id=em1.id,
    )
    inc2 = Incident(
        reference_code="INC-RACE-2",
        source="CITIZEN_REPORT",
        category="ROAD_CRASH",
        severity="HIGH",
        description="Race test incident 2",
        latitude=12.98,
        longitude=77.61,
        status="DISPATCH_APPROVED",
        emergency_id=em2.id,
    )
    seed_db.add_all([inc1, inc2])
    seed_db.commit()
    amb_id, i1_id, i2_id = amb.id, inc1.id, inc2.id
    seed_db.close()

    actor = {"sub": "1", "email": "admin@test.local", "role": "Administrator"}

    def _try_assign(target_inc_id: int) -> str:
        s = LocalSession()
        try:
            AssignmentService.assign_unit(s, incident_id=target_inc_id, ambulance_id=amb_id, actor=actor)
            return "SUCCESS"
        except AssignmentConflictError:
            return "CONFLICT"
        except Exception:
            return "LOCKED_OR_CONFLICT"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(_try_assign, [i1_id, i2_id]))

    assert outcomes.count("SUCCESS") == 1
    assert outcomes.count("CONFLICT") + outcomes.count("LOCKED_OR_CONFLICT") == 1

    verify_db = LocalSession()
    active_assignments = verify_db.query(Assignment).filter(Assignment.ambulance_id == amb_id, Assignment.status == "ACTIVE").all()
    assert len(active_assignments) == 1
    verify_db.close()
    eng.dispose()

