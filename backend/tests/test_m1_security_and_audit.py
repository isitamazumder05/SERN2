import os
import sqlite3
import subprocess
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.database.seed import seed_database_if_empty
from app.models.ambulance import Ambulance
from app.models.audit_log import AuditLog
from app.models.hospital import Hospital
from app.models.user import User
from app.routes.auth import create_access_token, get_jwt_secret, hash_password
from app.services.audit_service import AuditService
from app.services.dispatch_service import DispatchService
from app.services.ml_service import MLService
from app.services.spatial_service import SpatialService
from tests.conftest import MockPredictor, make_auth_headers


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/accidents", None),
        ("POST", "/api/accidents", {"latitude": 12.9, "longitude": 77.5, "sensor_data": {}}),
        ("POST", "/api/accidents/1/validate", {"confirmed": True}),
        ("POST", "/api/accidents/reset", None),
        ("GET", "/api/emergencies", None),
        ("PATCH", "/api/emergencies/1/status", {"status": "EN_ROUTE"}),
        ("POST", "/api/emergencies/1/dispatch", None),
        ("POST", "/api/emergencies/1/complete", None),
        ("POST", "/api/emergencies/1/cancel", None),
        ("POST", "/api/emergencies/1/assign-hospital", {"hospital_id": 1}),
        ("GET", "/api/ambulances", None),
        ("POST", "/api/ambulances", {"registration_number": "KA-X", "latitude": 12.9, "longitude": 77.6}),
        ("PATCH", "/api/ambulances/1", {"status": "UNAVAILABLE"}),
        ("PATCH", "/api/ambulances/1/location", {"latitude": 12.9, "longitude": 77.6}),
        ("PATCH", "/api/ambulances/1/availability", {"status": "AVAILABLE"}),
        ("POST", "/api/ambulances/1/telemetry", {"latitude": 12.9, "longitude": 77.6}),
        ("GET", "/api/hospitals", None),
        ("POST", "/api/hospitals", {"name": "H", "address": "A", "latitude": 12.9, "longitude": 77.6, "contact_information": "108"}),
        ("PATCH", "/api/hospitals/1", {"name": "H2"}),
        ("GET", "/api/traffic/intersections", None),
        ("GET", "/api/traffic/corridors", None),
        ("POST", "/api/traffic/preempt", {"intersection_id": "INT-MG-CORP", "action": "TOGGLE"}),
        ("POST", "/api/traffic/congestion", {"intersection_id": "INT-MG-CORP", "congestion_index": 50}),
        ("POST", "/api/traffic/recalculate/1", None),
        ("POST", "/api/traffic/corridors/1/evaluate-signals", {"current_latitude": 12.9, "current_longitude": 77.6}),
        ("POST", "/api/traffic/reset", None),
        ("GET", "/api/notifications", None),
        ("POST", "/api/notifications", {"recipient": "x", "notification_type": "INFO", "message": "hi"}),
        ("GET", "/api/routing/1", None),
        ("POST", "/api/routing/1/mock", None),
        ("GET", "/api/v1/audits", None),
    ],
)
def test_operational_endpoints_fail_closed_401(client: TestClient, method: str, path: str, body):
    resp = client.request(method, path, json=body)
    assert resp.status_code == 401

    bad_resp = client.request(
        method,
        path,
        json=body,
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert bad_resp.status_code == 401


def test_websocket_rejects_unauthenticated_connections(client: TestClient, admin_headers):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws") as ws:
            ws.receive_text()

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws?ticket=bad.ticket.value") as ws:
            ws.receive_text()

    # Retired long-lived query-string JWT must fail closed even with a valid signed JWT
    valid_jwt = admin_headers["Authorization"].split(" ", 1)[1]
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?token={valid_jwt}") as ws:
            ws.receive_text()


def test_role_isolation_and_403_boundaries(
    client: TestClient,
    citizen_headers,
    ambulance_headers,
    hospital_headers,
):
    # Citizens cannot access operational feeds or audit logs
    for method, path, body in [
        ("GET", "/api/accidents", None),
        ("GET", "/api/emergencies", None),
        ("GET", "/api/ambulances", None),
        ("GET", "/api/hospitals", None),
        ("GET", "/api/notifications", None),
        ("GET", "/api/traffic/intersections", None),
        ("GET", "/api/v1/audits", None),
    ]:
        r = client.request(method, path, json=body, headers=citizen_headers)
        assert r.status_code == 403

    # Ambulance & Hospital staff cannot invoke Administrator-only commands or read AuditLogs
    for staff_hdrs in (ambulance_headers, hospital_headers):
        assert client.post("/api/accidents/1/validate", json={"confirmed": True}, headers=staff_hdrs).status_code == 403
        assert client.post("/api/accidents/reset", headers=staff_hdrs).status_code == 403
        assert client.post("/api/emergencies/1/dispatch", headers=staff_hdrs).status_code == 403
        assert client.post("/api/emergencies/1/cancel", headers=staff_hdrs).status_code == 403
        assert client.post(
            "/api/ambulances",
            json={"registration_number": "KA-NOPE-1", "latitude": 12.9, "longitude": 77.6},
            headers=staff_hdrs,
        ).status_code == 403
        assert client.get("/api/v1/audits", headers=staff_hdrs).status_code == 403

    # Hospital staff cannot trigger traffic signal preemption
    assert (
        client.post(
            "/api/traffic/preempt",
            json={"intersection_id": "INT-MG-CORP", "action": "TOGGLE"},
            headers=hospital_headers,
        ).status_code
        == 403
    )


def test_demo_staff_db_binding_and_resource_ownership(
    client: TestClient, db_session: Session, monkeypatch
):
    from app.config import settings

    seed_database_if_empty(db_session)

    monkeypatch.setattr(settings, "DEMO_STAFF_LOGIN_ENABLED", True)
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_EMAIL", "amb.bound@sern.local")
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_PASSWORD", "AmbBound!1")
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_ID", "KA-01-EM-1080")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_EMAIL", "hosp.bound@sern.local")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_PASSWORD", "HospBound!1")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_ID", "HOSP-BLR-01")
    monkeypatch.setattr(settings, "DEMO_ADMIN_EMAIL", "admin.bound@sern.local")
    monkeypatch.setattr(settings, "DEMO_ADMIN_PASSWORD", "AdminBound!1")
    monkeypatch.setattr(settings, "DEMO_ADMIN_ID", "ADMIN-HQ-2026")

    amb_login = client.post(
        "/api/auth/staff-login",
        json={
            "email": "amb.bound@sern.local",
            "password": "AmbBound!1",
            "role": "Ambulance Staff",
            "credential_id": "KA-01-EM-1080",
        },
    )
    assert amb_login.status_code == 200
    amb_data = amb_login.json()
    own_amb_id = amb_data["user"]["ambulance_id"]
    assert own_amb_id is not None

    amb_hdrs = {"Authorization": f"Bearer {amb_data['token']}"}
    me_amb = client.get("/api/auth/me", headers=amb_hdrs).json()["user"]
    assert me_amb["ambulance_id"] == own_amb_id

    # Ambulance Staff can see and update ONLY their own assigned unit
    listed_ambs = client.get("/api/ambulances", headers=amb_hdrs).json()
    assert len(listed_ambs) == 1
    assert listed_ambs[0]["id"] == own_amb_id

    other_amb = db_session.query(Ambulance).filter(Ambulance.id != own_amb_id).first()
    assert other_amb is not None
    assert client.get(f"/api/ambulances/{other_amb.id}", headers=amb_hdrs).status_code == 403
    assert (
        client.patch(
            f"/api/ambulances/{other_amb.id}/location",
            json={"latitude": 12.95, "longitude": 77.60},
            headers=amb_hdrs,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/ambulances/{own_amb_id}/location",
            json={"latitude": 12.95, "longitude": 77.60},
            headers=amb_hdrs,
        ).status_code
        == 200
    )

    # Hospital Staff binding & ownership
    hosp_login = client.post(
        "/api/auth/staff-login",
        json={
            "email": "hosp.bound@sern.local",
            "password": "HospBound!1",
            "role": "Hospital Staff",
            "credential_id": "HOSP-BLR-01",
        },
    )
    assert hosp_login.status_code == 200
    hosp_data = hosp_login.json()
    own_hosp_id = hosp_data["user"]["hospital_id"]
    assert own_hosp_id is not None
    hosp_hdrs = {"Authorization": f"Bearer {hosp_data['token']}"}

    other_hosp = db_session.query(Hospital).filter(Hospital.id != own_hosp_id).first()
    assert other_hosp is not None
    assert (
        client.patch(
            f"/api/hospitals/{other_hosp.id}",
            json={"contact_information": "9999999999"},
            headers=hosp_hdrs,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/hospitals/{own_hosp_id}",
            json={"contact_information": "+91-80-61222001"},
            headers=hosp_hdrs,
        ).status_code
        == 200
    )


def test_inactive_user_token_rejected_401(client: TestClient, db_session: Session):
    user = User(
        name="Disabled User",
        email="disabled@sern.local",
        password_hash=hash_password("Secret!123"),
        role="Public Citizen",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    token = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    user.is_active = False
    db_session.commit()

    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.post(
        "/api/auth/login",
        json={"email": "disabled@sern.local", "password": "Secret!123"},
    ).status_code == 403


def test_jwt_secret_configuration_enforced_in_strict_mode(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "JWT_SECRET", "")
    monkeypatch.setattr(settings, "JWT_REQUIRE_CONFIGURED", True)
    with pytest.raises(RuntimeError):
        get_jwt_secret()

    monkeypatch.setattr(settings, "JWT_REQUIRE_CONFIGURED", False)
    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(RuntimeError):
        get_jwt_secret()

    monkeypatch.setattr(settings, "JWT_SECRET", "short-secret")
    with pytest.raises(RuntimeError):
        get_jwt_secret()

    strong_secret = "configured-test-secret-value-at-least-32-chars"
    monkeypatch.setattr(settings, "JWT_SECRET", strong_secret)
    assert get_jwt_secret() == strong_secret


def test_audit_log_immutability_and_admin_query(admin_client: TestClient, db_session: Session):
    # Create ambulance via admin to produce an audit log entry
    create_amb = admin_client.post(
        "/api/ambulances",
        json={"registration_number": "KA-AUD-100", "latitude": 12.97, "longitude": 77.60},
    )
    assert create_amb.status_code == 201
    amb_id = create_amb.json()["id"]

    audits_resp = admin_client.get(f"/api/v1/audits?ambulance_id={amb_id}")
    assert audits_resp.status_code == 200
    body = audits_resp.json()
    assert body["total"] >= 1
    audit_id = body["items"][0]["id"]
    assert body["items"][0]["action"] == "AMBULANCE_REGISTERED"

    # Mutating / deleting HTTP methods must be rejected (405 Method Not Allowed)
    for method in ("PUT", "PATCH", "DELETE"):
        assert admin_client.request(method, "/api/v1/audits").status_code == 405
        assert admin_client.request(method, f"/api/v1/audits/{audit_id}").status_code == 405

    # ORM-level append-only enforcement
    log_row = db_session.query(AuditLog).filter(AuditLog.id == audit_id).first()
    log_row.action = "TAMPERED"
    with pytest.raises(PermissionError):
        db_session.commit()
    db_session.rollback()

    log_row = db_session.query(AuditLog).filter(AuditLog.id == audit_id).first()
    db_session.delete(log_row)
    with pytest.raises(PermissionError):
        db_session.commit()
    db_session.rollback()


def test_bugfixes_corridors_filters_and_dispatch_import(admin_client: TestClient, db_session: Session):
    # 1. GET /api/traffic/corridors must return 200 list and clear on emergency completion
    corr_empty = admin_client.get("/api/traffic/corridors")
    assert corr_empty.status_code == 200
    assert isinstance(corr_empty.json(), list)

    amb = admin_client.post(
        "/api/ambulances",
        json={"registration_number": "KA-BUG-01", "latitude": 12.9718, "longitude": 77.5948},
    ).json()

    mock_svc = MLService(predictor_instance=MockPredictor(detected=True, probability=0.92))
    with patch("app.routes.accidents.ml_service", mock_svc):
        acc = admin_client.post(
            "/api/accidents",
            json={
                "latitude": 12.9716,
                "longitude": 77.5946,
                "vehicle_size": "car",
                "gyro_is_hd": True,
                "sensor_data": {
                    "gsensor": [[50.0, 60.0, 70.0]],
                    "gyro": [[10.0, 20.0, 30.0]],
                    "gps_speed": [90.0, 0.0],
                    "vehiclesize": "car",
                    "gyro_is_hd": True,
                },
            },
        ).json()
        # 2. auto_dispatch=True is rejected by M6 S-06 safeguard; manual validation + explicit assignment works
        blocked_auto = admin_client.post(
            f"/api/accidents/{acc['id']}/validate",
            json={"confirmed": True, "auto_dispatch": True},
        )
        assert blocked_auto.status_code == 409

        val_resp = admin_client.post(
            f"/api/accidents/{acc['id']}/validate",
            json={"confirmed": True},
        )
        assert val_resp.status_code == 200
        em_id = val_resp.json()["emergency"]["id"]

        inc_items = admin_client.get("/api/v1/incidents").json().get("items", [])
        linked_inc = next(item for item in inc_items if item.get("emergency_id") == em_id)
        assert admin_client.post(
            f"/api/v1/incidents/{linked_inc['id']}/approve-dispatch",
            json={"notes": "Explicit dispatch approval"},
        ).status_code == 200

        hosp = admin_client.post(
            "/api/hospitals",
            json={
                "name": "M1 Bugfix Verified Hospital",
                "address": "100 M1 Rd",
                "latitude": 12.9800,
                "longitude": 77.6100,
                "contact_information": "108",
                "is_active": True,
            },
        ).json()
        assign_resp = admin_client.post(
            "/api/v1/assignments",
            json={"emergency_id": em_id, "ambulance_id": amb["id"], "hospital_id": hosp["id"]},
        )
        assert assign_resp.status_code == 201

    preempt = admin_client.post("/api/traffic/preempt", json={"emergency_id": em_id, "action": "ACTIVATE"})
    assert preempt.status_code == 200
    active_corrs = admin_client.get("/api/traffic/corridors").json()
    assert any(c["emergency_id"] == em_id for c in active_corrs)

    # Legacy direct completion endpoints are blocked (410/409); explicit cancel also clears green corridor
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "EN_ROUTE"}).status_code == 200
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "AT_SCENE"}).status_code == 200
    assert admin_client.post(f"/api/emergencies/{em_id}/complete").status_code == 410
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "COMPLETED"}).status_code == 409
    assert admin_client.post(f"/api/emergencies/{em_id}/cancel").status_code == 200
    cleared_corrs = admin_client.get("/api/traffic/corridors").json()
    assert all(c["emergency_id"] != em_id for c in cleared_corrs)

    # 3. Inactive or unapproved hospitals excluded by SpatialService
    db_session.add(
        Hospital(
            hospital_code="HOSP-INACT",
            name="Inactive Hosp",
            address="Addr 1",
            latitude=12.9716,
            longitude=77.5946,
            contact_information="100",
            is_active=False,
            approval_status="APPROVED",
        )
    )
    db_session.add(
        Hospital(
            hospital_code="HOSP-PEND",
            name="Pending Hosp",
            address="Addr 2",
            latitude=12.9716,
            longitude=77.5946,
            contact_information="101",
            is_active=True,
            approval_status="PENDING",
        )
    )
    active_hosp = Hospital(
        hospital_code="HOSP-ACT",
        name="Approved Active Hosp",
        address="Addr 3",
        latitude=12.9800,
        longitude=77.6100,
        contact_information="102",
        is_active=True,
        approval_status="APPROVED",
    )
    db_session.add(active_hosp)
    db_session.commit()

    nearest = SpatialService.find_nearest_hospitals(db_session, 12.9716, 77.5946, limit=5)
    names = [h.name for h, _ in nearest]
    assert "Approved Active Hosp" in names
    assert "Inactive Hosp" not in names
    assert "Pending Hosp" not in names


def test_alembic_upgrade_and_downgrade_round_trip(tmp_path):
    db_file = tmp_path / "alembic_roundtrip.db"
    db_url = "sqlite:///" + str(db_file).replace("\\", "/")
    alembic_ini = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))

    # Start from 0001 baseline, seed Phase 1 rows, upgrade -> downgrade -> upgrade
    for args in (
        ["upgrade", "0001_phase1_baseline"],
        ["upgrade", "head"],
        ["downgrade", "0001_phase1_baseline"],
        ["upgrade", "head"],
    ):
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", alembic_ini, "-x", f"db_url={db_url}", *args],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{args} failed: {res.stdout}\n{res.stderr}"

    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()
    tables = {row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()
    assert {"incidents", "incident_media", "incident_events", "hospital_capacity_history", "audit_logs"}.issubset(tables)
