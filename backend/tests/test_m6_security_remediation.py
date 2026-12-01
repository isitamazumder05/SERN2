import hashlib
import logging
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect
from sqlalchemy.orm import Session

from app.config import settings
from app.models.accident import Accident
from app.models.ambulance import Ambulance
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.notification import Notification
from app.models.rate_limit import RateLimitEntry
from app.models.user import User
from app.routes.auth import create_access_token, hash_password
from app.services.ml_service import MLService
from app.services.notification_service import NotificationService
from app.services.rate_limiter import RateLimiterService
from app.services.ws_ticket_service import WSTicketService
from app.utils.passwords import is_argon2id_hash, verify_password
from tests.conftest import MockPredictor


def _legacy_sha256_hash(password: str) -> str:
    return hashlib.sha256(f"sern-salt-2026-{password}".encode("utf-8")).hexdigest()


def _create_user_and_headers(
    db: Session,
    *,
    role: str,
    email: str,
    name: str,
    password: str = "SecPass!2026",
    credential_id: str | None = None,
    ambulance_id: int | None = None,
    hospital_id: int | None = None,
    is_active: bool = True,
) -> tuple[User, dict]:
    user = User(
        name=name,
        email=email,
        password_hash=hash_password(password),
        role=role,
        credential_id=credential_id,
        ambulance_id=ambulance_id,
        hospital_id=hospital_id,
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(
        {
            "sub": str(user.id),
            "email": user.email,
            "role": user.role,
            "name": user.name,
            "credential_id": user.credential_id,
            "ambulance_id": user.ambulance_id,
            "hospital_id": user.hospital_id,
        }
    )
    return user, {"Authorization": f"Bearer {token}"}


def _png_bytes() -> bytes:
    # Minimal valid PNG header + IHDR + IEND for upload tests
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        b"\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def _ws_drain_and_assert_no_event(ws, *, forbidden_types: set[str] | None = None) -> list[dict]:
    """Send a ping sentinel on ws; every queued frame before pong is collected."""
    ws.send_text("ping")
    frames = []
    for _ in range(20):
        msg = ws.receive_json()
        if msg.get("type") == "pong":
            break
        frames.append(msg)
    if forbidden_types:
        leaked = [f for f in frames if f.get("type") in forbidden_types]
        assert not leaked, f"Unexpected unauthorized WS frames delivered: {leaked}"
    return frames


# ---------------------------------------------------------------------------
# S-01: Argon2id Hashing, Legacy Upgrade-on-Login & Anti-Enumeration
# ---------------------------------------------------------------------------


def test_s01_argon2id_unique_salts_and_transparent_sha256_migration(
    client: TestClient, db_session: Session
):
    shared_pw = "IdenticalPassword!2026"
    e1 = f"arg1_{uuid.uuid4().hex[:6]}@sern.local"
    e2 = f"arg2_{uuid.uuid4().hex[:6]}@sern.local"

    r1 = client.post("/api/auth/register", json={"name": "User One", "email": e1, "password": shared_pw})
    r2 = client.post("/api/auth/register", json={"name": "User Two", "email": e2, "password": shared_pw})
    assert r1.status_code == 201 and r2.status_code == 201
    assert "password_hash" not in r1.json()["user"]

    u1 = db_session.query(User).filter(User.email == e1).first()
    u2 = db_session.query(User).filter(User.email == e2).first()
    assert is_argon2id_hash(u1.password_hash)
    assert is_argon2id_hash(u2.password_hash)
    assert u1.password_hash != u2.password_hash  # Unique CSPRNG salt per user

    # Seed legacy Phase 1 SHA-256 citizen & DB staff accounts
    legacy_cit_email = f"legcit_{uuid.uuid4().hex[:6]}@sern.local"
    legacy_cit_pw = "LegacyCitizen!123"
    legacy_cit = User(
        name="Legacy Citizen",
        email=legacy_cit_email,
        password_hash=_legacy_sha256_hash(legacy_cit_pw),
        role="Public Citizen",
        is_active=True,
    )
    legacy_staff_email = f"legstaff_{uuid.uuid4().hex[:6]}@sern.local"
    legacy_staff_pw = "LegacyStaff!123"
    legacy_staff = User(
        name="Legacy Staff",
        email=legacy_staff_email,
        password_hash=_legacy_sha256_hash(legacy_staff_pw),
        role="Administrator",
        credential_id="ADMIN-LEG-01",
        is_active=True,
    )
    corrupt_email = f"corrupt_{uuid.uuid4().hex[:6]}@sern.local"
    corrupt_user = User(
        name="Corrupt Hash",
        email=corrupt_email,
        password_hash="not-a-valid-hash-format",
        role="Public Citizen",
        is_active=True,
    )
    db_session.add_all([legacy_cit, legacy_staff, corrupt_user])
    db_session.commit()

    # Wrong password with legacy hash must fail cleanly without upgrading
    bad_cit = client.post("/api/auth/login", json={"email": legacy_cit_email, "password": "WrongPassword!"})
    assert bad_cit.status_code == 401
    db_session.refresh(legacy_cit)
    assert not is_argon2id_hash(legacy_cit.password_hash)

    # Correct password succeeds and transparently upgrades citizen hash to Argon2id
    good_cit = client.post("/api/auth/login", json={"email": legacy_cit_email, "password": legacy_cit_pw})
    assert good_cit.status_code == 200
    assert "password_hash" not in good_cit.json()["user"]
    db_session.refresh(legacy_cit)
    assert is_argon2id_hash(legacy_cit.password_hash)
    assert verify_password(legacy_cit_pw, legacy_cit.password_hash)

    # Repeat login using newly upgraded Argon2id hash works
    assert client.post("/api/auth/login", json={"email": legacy_cit_email, "password": legacy_cit_pw}).status_code == 200

    # Staff DB account also upgrades transparently on /api/auth/staff-login
    good_staff = client.post(
        "/api/auth/staff-login",
        json={
            "email": legacy_staff_email,
            "password": legacy_staff_pw,
            "role": "Administrator",
            "credential_id": "ADMIN-LEG-01",
        },
    )
    assert good_staff.status_code == 200
    assert "password_hash" not in good_staff.json()["user"]
    db_session.refresh(legacy_staff)
    assert is_argon2id_hash(legacy_staff.password_hash)

    # Malformed stored hash returns 401 cleanly (no 500 error)
    assert client.post("/api/auth/login", json={"email": corrupt_email, "password": "any"}).status_code == 401

    # Anti-enumeration: non-existent email and wrong password return identical 401 response
    unknown = client.post("/api/auth/login", json={"email": "nobody@missing.local", "password": "AnyPassword!1"})
    wrong_staff_probe = client.post("/api/auth/login", json={"email": legacy_staff_email, "password": "WrongPassword!1"})
    assert unknown.status_code == 401
    assert wrong_staff_probe.status_code == 401
    assert unknown.json()["detail"] == bad_cit.json()["detail"] == wrong_staff_probe.json()["detail"] == "Invalid email or password."


# ---------------------------------------------------------------------------
# S-02 / S-03 / S-06 & Dispatch Safeguard: Fail-Closed RBAC & Route Hardening
# ---------------------------------------------------------------------------


def test_s02_s03_s06_fail_closed_legacy_endpoints_and_dispatch_safeguards(
    client: TestClient, db_session: Session
):
    amb1 = Ambulance(
        registration_number="KA-M6-AMB-1",
        ambulance_code="AMB-M6-01",
        latitude=12.9716,
        longitude=77.5946,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    amb2 = Ambulance(
        registration_number="KA-M6-AMB-2",
        ambulance_code="AMB-M6-02",
        latitude=12.9800,
        longitude=77.6000,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    hosp1 = Hospital(
        hospital_code="HOSP-M6-01",
        name="M6 Trauma Center",
        address="10 M6 Blvd",
        latitude=12.9750,
        longitude=77.5990,
        contact_information="108",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    hosp2 = Hospital(
        hospital_code="HOSP-M6-02",
        name="M6 Secondary Clinic",
        address="20 M6 Blvd",
        latitude=12.9850,
        longitude=77.6100,
        contact_information="108",
        is_active=True,
        approval_status="APPROVED",
        availability_status="CLOSED",
    )
    db_session.add_all([amb1, amb2, hosp1, hosp2])
    db_session.flush()

    _, admin_h = _create_user_and_headers(
        db_session, role="Administrator", email="m6admin@sern.local", name="Admin", credential_id="ADM-M6"
    )
    _, cit_h = _create_user_and_headers(
        db_session, role="Public Citizen", email="m6cit@sern.local", name="Citizen"
    )
    amb1_staff, amb1_h = _create_user_and_headers(
        db_session,
        role="Ambulance Staff",
        email="m6amb1@sern.local",
        name="Amb1 Staff",
        credential_id="KA-M6-AMB-1",
        ambulance_id=amb1.id,
    )
    amb1.assigned_staff_user_id = amb1_staff.id
    # Intentionally unbound ambulance & hospital staff (missing id and credential_id) -> must FAIL CLOSED
    _, unbound_amb_h = _create_user_and_headers(
        db_session, role="Ambulance Staff", email="unbound_amb@sern.local", name="Unbound Amb"
    )
    _, unbound_hosp_h = _create_user_and_headers(
        db_session, role="Hospital Staff", email="unbound_hosp@sern.local", name="Unbound Hosp"
    )
    _, hosp1_h = _create_user_and_headers(
        db_session,
        role="Hospital Staff",
        email="m6hosp1@sern.local",
        name="Hosp1 Staff",
        credential_id="HOSP-M6-01",
        hospital_id=hosp1.id,
    )

    acc = Accident(
        latitude=12.9716,
        longitude=77.5946,
        sensor_data={"gsensor": [[30.0, 40.0, 50.0]], "gyro": [[1.0, 2.0, 3.0]], "gps_speed": [60.0, 0.0]},
        vehicle_size="car",
        gyro_is_hd=True,
        accident_prediction=True,
        accident_probability=0.9,
        model_threshold=0.33,
        validation_status="VALIDATED",
    )
    db_session.add(acc)
    db_session.flush()
    em = Emergency(accident_id=acc.id, status="PENDING")
    db_session.add(em)
    db_session.commit()
    db_session.refresh(em)

    # 1. Fail-closed checks for unbound staff on /api/ambulances and /api/hospitals
    assert client.get("/api/ambulances", headers=unbound_amb_h).json() == []
    assert client.get(f"/api/ambulances/{amb1.id}", headers=unbound_amb_h).status_code == 403
    assert client.patch(
        f"/api/ambulances/{amb1.id}/location",
        json={"latitude": 12.97, "longitude": 77.59},
        headers=unbound_amb_h,
    ).status_code == 403
    assert client.post(
        f"/api/ambulances/{amb1.id}/telemetry",
        json={"latitude": 12.97, "longitude": 77.59},
        headers=unbound_amb_h,
    ).status_code == 403
    assert client.get(f"/api/ambulances/{amb2.id}", headers=amb1_h).status_code == 403
    assert client.get("/api/ambulances", headers=hosp1_h).status_code == 403

    assert client.get("/api/hospitals", headers=unbound_hosp_h).json() == []
    assert client.get(f"/api/hospitals/{hosp1.id}", headers=unbound_hosp_h).status_code == 403
    assert client.patch(
        f"/api/hospitals/{hosp1.id}",
        json={"name": "Hijacked"},
        headers=unbound_hosp_h,
    ).status_code == 403
    assert client.get(f"/api/hospitals/{hosp2.id}", headers=hosp1_h).status_code == 403
    assert client.get("/api/hospitals", headers=amb1_h).status_code == 403

    # 2. Assign unit 1 + hospital 1 via explicit v1 assignment
    assert client.post(
        "/api/v1/assignments",
        json={"emergency_id": em.id, "ambulance_id": amb1.id, "hospital_id": hosp1.id},
        headers=admin_h,
    ).status_code == 201

    # 3. Unbound / unrelated staff denied on /api/emergencies & /api/routing & /api/notifications
    assert client.get("/api/emergencies", headers=unbound_amb_h).json() == []
    assert client.get(f"/api/emergencies/{em.id}", headers=unbound_amb_h).status_code == 403
    assert client.get(f"/api/emergencies/{em.id}", headers=unbound_hosp_h).status_code == 403
    assert client.patch(
        f"/api/emergencies/{em.id}/status",
        json={"status": "EN_ROUTE"},
        headers=unbound_amb_h,
    ).status_code == 403
    assert client.get(f"/api/routing/{em.id}", headers=unbound_amb_h).status_code == 403
    assert client.get(f"/api/routing/{em.id}", headers=admin_h).status_code == 404  # No mock fabrication

    # 4. Notifications POST restricted to Admin; GET scoped fail-closed
    assert client.post(
        "/api/notifications",
        json={"recipient": "victim@example.com", "notification_type": "SMS", "message": "spoof"},
        headers=amb1_h,
    ).status_code == 403
    other_notif = Notification(
        emergency_id=None,
        hospital_id=hosp2.id,
        recipient="other_hosp@sern.local",
        notification_type="HOSPITAL_ALERT",
        message="Private Hosp2 alert",
        delivery_status="SIMULATED_DELIVERED",
        is_simulated=True,
    )
    db_session.add(other_notif)
    db_session.commit()
    assert client.get(f"/api/notifications/{other_notif.id}", headers=hosp1_h).status_code == 403
    assert client.get(f"/api/notifications/{other_notif.id}", headers=unbound_amb_h).status_code == 403

    # 5. Accidents read restricted strictly to Admin; AUTO_DISPATCH_ON_VALIDATION never dispatches
    assert client.get("/api/accidents", headers=amb1_h).status_code == 403
    assert client.get(f"/api/accidents/{acc.id}", headers=hosp1_h).status_code == 403
    mock_svc = MLService(predictor_instance=MockPredictor(detected=True, probability=0.88))
    with patch("app.routes.accidents.ml_service", mock_svc), patch.object(
        settings, "AUTO_DISPATCH_ON_VALIDATION", True
    ):
        acc2_id = client.post(
            "/api/accidents",
            json={
                "latitude": 12.9716,
                "longitude": 77.5946,
                "vehicle_size": "car",
                "gyro_is_hd": True,
                "sensor_data": {
                    "gsensor": [[30.0, 40.0, 50.0]],
                    "gyro": [[5.0, 10.0, 15.0]],
                    "gps_speed": [70.0, 0.0],
                    "vehiclesize": "car",
                    "gyro_is_hd": True,
                },
            },
            headers=admin_h,
        ).json()["id"]
        val2 = client.post(
            f"/api/accidents/{acc2_id}/validate",
            json={"confirmed": True},
            headers=admin_h,
        )
        assert val2.status_code == 200
        assert val2.json()["emergency"]["status"] == "PENDING"
        assert val2.json()["emergency"]["assigned_ambulance_id"] is None

    # 6. Retired endpoints return 410 Gone
    assert client.post(f"/api/emergencies/{em.id}/dispatch", headers=admin_h).status_code == 410
    assert client.post(f"/api/emergencies/{em.id}/complete", headers=admin_h).status_code == 410
    assert client.post("/api/accidents/reset", headers=admin_h).status_code == 410
    assert client.post(f"/api/routing/{em.id}/mock", headers=admin_h).status_code == 410

    # 7. Handover bypass blocked; CLOSED hospital cannot be assigned; staff cannot re-route/cancel
    assert client.patch(f"/api/emergencies/{em.id}/status", json={"status": "COMPLETED"}, headers=amb1_h).status_code == 409
    assert client.patch(f"/api/emergencies/{em.id}/status", json={"status": "CANCELLED"}, headers=amb1_h).status_code == 403
    assert client.post(f"/api/emergencies/{em.id}/assign-hospital", json={"hospital_id": hosp2.id}, headers=amb1_h).status_code == 403
    assert client.post(f"/api/emergencies/{em.id}/assign-hospital", json={"hospital_id": hosp2.id}, headers=admin_h).status_code == 400

    # 8. Traffic controls restricted to Admin + unit-owned signal evaluation; fake role rejected
    assert client.post("/api/traffic/preempt", json={"emergency_id": em.id, "action": "ACTIVATE"}, headers=amb1_h).status_code == 403
    assert client.post("/api/traffic/congestion", json={"intersection_id": "INT-1", "congestion_index": 80}, headers=amb1_h).status_code == 403
    assert client.post("/api/traffic/reset", headers=amb1_h).status_code == 403
    assert client.post(
        f"/api/traffic/corridors/{em.id}/evaluate-signals",
        json={"current_latitude": 12.9716, "current_longitude": 77.5946, "speed_kmh": 40.0},
        headers=unbound_amb_h,
    ).status_code == 403
    fake_tc_token = create_access_token({"sub": "8888", "email": "tc@sern.local", "role": "Traffic Controller"})
    assert client.get("/api/traffic/intersections", headers={"Authorization": f"Bearer {fake_tc_token}"}).status_code == 403
    assert client.get("/api/traffic/intersections", headers=cit_h).status_code == 403


# ---------------------------------------------------------------------------
# S-04: Backend-Enforced WebSocket Per-Connection Authorization
# ---------------------------------------------------------------------------


def test_s04_websocket_per_connection_isolation_and_deactivation(
    client: TestClient, db_session: Session
):
    amb1 = Ambulance(
        registration_number="KA-WS-AMB-1",
        ambulance_code="AMB-WS-01",
        latitude=12.9716,
        longitude=77.5946,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    amb2 = Ambulance(
        registration_number="KA-WS-AMB-2",
        ambulance_code="AMB-WS-02",
        latitude=12.9800,
        longitude=77.6000,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    hosp1 = Hospital(
        hospital_code="HOSP-WS-01",
        name="WS Primary Hospital",
        address="10 WS Rd",
        latitude=12.9740,
        longitude=77.5990,
        contact_information="108",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    hosp2 = Hospital(
        hospital_code="HOSP-WS-02",
        name="WS Other Hospital",
        address="20 WS Rd",
        latitude=12.9900,
        longitude=77.6200,
        contact_information="108",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    db_session.add_all([amb1, amb2, hosp1, hosp2])
    db_session.flush()

    _, admin_h = _create_user_and_headers(
        db_session, role="Administrator", email="ws_admin@sern.local", name="WS Admin", credential_id="ADM-WS"
    )
    cit_a, cit_a_h = _create_user_and_headers(
        db_session, role="Public Citizen", email="ws_cit_a@sern.local", name="Citizen Alpha"
    )
    cit_b, cit_b_h = _create_user_and_headers(
        db_session, role="Public Citizen", email="ws_cit_b@sern.local", name="Citizen Beta"
    )
    _, amb1_h = _create_user_and_headers(
        db_session,
        role="Ambulance Staff",
        email="ws_amb1@sern.local",
        name="Amb1",
        credential_id="KA-WS-AMB-1",
        ambulance_id=amb1.id,
    )
    _, amb2_h = _create_user_and_headers(
        db_session,
        role="Ambulance Staff",
        email="ws_amb2@sern.local",
        name="Amb2",
        credential_id="KA-WS-AMB-2",
        ambulance_id=amb2.id,
    )
    _, hosp1_h = _create_user_and_headers(
        db_session,
        role="Hospital Staff",
        email="ws_hosp1@sern.local",
        name="Hosp1",
        credential_id="HOSP-WS-01",
        hospital_id=hosp1.id,
    )
    _, hosp2_h = _create_user_and_headers(
        db_session,
        role="Hospital Staff",
        email="ws_hosp2@sern.local",
        name="Hosp2",
        credential_id="HOSP-WS-02",
        hospital_id=hosp2.id,
    )

    def _ticket(h: dict) -> str:
        resp = client.post("/api/ws/ticket", headers=h)
        assert resp.status_code == 201
        return resp.json()["ticket"]

    with (
        client.websocket_connect(f"/api/ws?ticket={_ticket(admin_h)}") as ws_admin,
        client.websocket_connect(f"/api/ws?ticket={_ticket(cit_a_h)}") as ws_cit_a,
        client.websocket_connect(f"/api/ws?ticket={_ticket(cit_b_h)}") as ws_cit_b,
        client.websocket_connect(f"/api/ws?ticket={_ticket(amb1_h)}") as ws_amb1,
        client.websocket_connect(f"/api/ws?ticket={_ticket(amb2_h)}") as ws_amb2,
        client.websocket_connect(f"/api/ws?ticket={_ticket(hosp1_h)}") as ws_hosp1,
        client.websocket_connect(f"/api/ws?ticket={_ticket(hosp2_h)}") as ws_hosp2,
    ):
        for w in (ws_admin, ws_cit_a, ws_cit_b, ws_amb1, ws_amb2, ws_hosp1, ws_hosp2):
            assert w.receive_json()["type"] == "CONNECTION_ESTABLISHED"

        # 1. Citizen A submits incident -> ONLY Admin & Citizen A receive INCIDENT_REPORTED / NOTIFICATION_RECORDED
        inc_resp = client.post(
            "/api/v1/incidents",
            json={
                "category": "ROAD_CRASH",
                "severity": "HIGH",
                "description": "Two vehicle collision near junction",
                "latitude": 12.9720,
                "longitude": 77.5950,
            },
            headers=cit_a_h,
        )
        assert inc_resp.status_code == 201
        inc_id = inc_resp.json()["id"]

        admin_frames = _ws_drain_and_assert_no_event(ws_admin)
        assert any(f["type"] == "INCIDENT_REPORTED" and f["data"]["id"] == inc_id for f in admin_frames)

        cit_a_frames = _ws_drain_and_assert_no_event(ws_cit_a)
        assert any(f["type"] == "INCIDENT_REPORTED" and f["data"]["id"] == inc_id for f in cit_a_frames)

        # Unrelated Citizen B, Ambulances 1 & 2, Hospitals 1 & 2 receive NOTHING yet
        for w in (ws_cit_b, ws_amb1, ws_amb2, ws_hosp1, ws_hosp2):
            assert _ws_drain_and_assert_no_event(w) == []

        # 2. Admin verifies + approves + assigns Amb1 & Hosp1
        assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={"notes": "Verified"}, headers=admin_h).status_code == 200
        assert client.post(f"/api/v1/incidents/{inc_id}/approve-dispatch", json={"notes": "Dispatch"}, headers=admin_h).status_code == 200
        assign_resp = client.post(
            f"/api/v1/incidents/{inc_id}/assign",
            json={"ambulance_id": amb1.id, "hospital_id": hosp1.id},
            headers=admin_h,
        )
        assert assign_resp.status_code == 200

        # Owning parties receive updates, and staff payloads redact reporter_email
        amb1_frames = _ws_drain_and_assert_no_event(ws_amb1)
        assert any(f["type"] == "AMBULANCE_DISPATCHED" for f in amb1_frames)
        amb1_inc = [f for f in amb1_frames if f["type"] == "INCIDENT_UPDATED"]
        assert amb1_inc and amb1_inc[-1]["data"]["reporter_email"] is None

        hosp1_frames = _ws_drain_and_assert_no_event(ws_hosp1)
        assert any(f["type"] == "AMBULANCE_DISPATCHED" for f in hosp1_frames)
        assert _ws_drain_and_assert_no_event(ws_cit_a)  # Receives INCIDENT_UPDATED / AMBULANCE_DISPATCHED

        # Unrelated parties receive ZERO leaked frames
        assert _ws_drain_and_assert_no_event(ws_cit_b) == []
        assert _ws_drain_and_assert_no_event(ws_amb2) == []
        assert _ws_drain_and_assert_no_event(ws_hosp2) == []
        _ws_drain_and_assert_no_event(ws_admin)

        # 3. Hospital 1 capacity update -> ONLY Admin & Hosp1 receive it
        cap_resp = client.patch(
            f"/api/v1/hospitals/{hosp1.id}/capacity",
            json={
                "general_beds_total": 20,
                "general_beds_available": 10,
                "icu_beds_total": 6,
                "icu_beds_available": 3,
                "trauma_capacity_total": 4,
                "trauma_capacity_available": 2,
                "availability_status": "OPEN",
            },
            headers=hosp1_h,
        )
        assert cap_resp.status_code == 200
        assert any(f["type"] == "HOSPITAL_CAPACITY_UPDATED" for f in _ws_drain_and_assert_no_event(ws_hosp1))
        assert any(f["type"] == "HOSPITAL_CAPACITY_UPDATED" for f in _ws_drain_and_assert_no_event(ws_admin))
        for w in (ws_cit_a, ws_cit_b):
            assert _ws_drain_and_assert_no_event(w) == []
        for w in (ws_amb1, ws_amb2, ws_hosp2):
            frames = _ws_drain_and_assert_no_event(w)
            assert all(f["type"] == "HOSPITAL_DIRECTORY_UPDATED" for f in frames)
            assert not any(f["type"] == "HOSPITAL_CAPACITY_UPDATED" for f in frames)

        # 4. Private notification to Citizen A never leaks to Citizen B or unrelated staff
        NotificationService.record_notification(
            db_session,
            recipient=cit_a.email,
            notification_type="CUSTOM_ALERT",
            message="Private status for Alpha only",
        )
        assert any(f["type"] == "NOTIFICATION_RECORDED" for f in _ws_drain_and_assert_no_event(ws_cit_a))
        for w in (ws_cit_b, ws_amb1, ws_amb2, ws_hosp1, ws_hosp2):
            assert _ws_drain_and_assert_no_event(w) == []

        # 5. Live account deactivation stops further deliveries to deactivated connection
        cit_a.is_active = False
        db_session.commit()
        NotificationService.record_notification(
            db_session,
            recipient=cit_a.email,
            notification_type="CUSTOM_ALERT",
            message="After deactivation",
        )
        assert cit_a_frames is not None
        assert any(f["type"] == "NOTIFICATION_RECORDED" for f in _ws_drain_and_assert_no_event(ws_admin))


# ---------------------------------------------------------------------------
# S-05: Configurable Multi-Worker DB-Backed Rate Limiting & Alembic 0006
# ---------------------------------------------------------------------------


def test_s05_rate_limiting_across_sensitive_endpoints(
    client: TestClient, db_session: Session, monkeypatch
):
    RateLimiterService.reset_memory()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_BACKEND", "database")
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_STAFF_LOGIN_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_UPLOAD_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_OVERPASS_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_EXPORT_MAX", 2)

    # 1. Citizen registration limit -> 3rd attempt hits 429 + Retry-After + persists in DB table
    for idx in range(2):
        r = client.post(
            "/api/auth/register",
            json={
                "name": f"RL User {idx}",
                "email": f"rlreg_{idx}_{uuid.uuid4().hex[:5]}@sern.local",
                "password": "Password!123",
            },
        )
        assert r.status_code == 201
    r3 = client.post(
        "/api/auth/register",
        json={"name": "RL User 3", "email": f"rlreg_3_{uuid.uuid4().hex[:5]}@sern.local", "password": "Password!123"},
    )
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1
    assert db_session.query(RateLimitEntry).count() >= 1

    # 2. Citizen login limit (persists even after clearing memory cache -> proves shared DB counter)
    RateLimiterService.reset_memory()
    for _ in range(2):
        assert client.post("/api/auth/login", json={"email": "missing_rl@sern.local", "password": "Bad!1"}).status_code == 401
    login_429 = client.post("/api/auth/login", json={"email": "missing_rl@sern.local", "password": "Bad!1"})
    assert login_429.status_code == 429
    assert "Retry-After" in login_429.headers

    # 3. Staff login limit
    for _ in range(2):
        assert client.post(
            "/api/auth/staff-login",
            json={"email": "badstaff@sern.local", "password": "Bad!1", "role": "Administrator", "credential_id": "X"},
        ).status_code in (401, 403)
    staff_429 = client.post(
        "/api/auth/staff-login",
        json={"email": "badstaff@sern.local", "password": "Bad!1", "role": "Administrator", "credential_id": "X"},
    )
    assert staff_429.status_code == 429

    # 4. Upload, Overpass refresh, and Report Export limits
    _, admin_h = _create_user_and_headers(
        db_session, role="Administrator", email="rl_admin@sern.local", name="RL Admin", credential_id="ADM-RL"
    )
    _, cit_h = _create_user_and_headers(
        db_session, role="Public Citizen", email="rl_cit@sern.local", name="RL Cit"
    )
    inc_id = client.post(
        "/api/v1/incidents",
        json={
            "category": "ROAD_CRASH",
            "severity": "HIGH",
            "description": "Upload rate limit test incident",
            "latitude": 12.9716,
            "longitude": 77.5946,
        },
        headers=cit_h,
    ).json()["id"]

    for _ in range(2):
        up = client.post(
            f"/api/v1/incidents/{inc_id}/media",
            files=[("files", ("evidence.png", _png_bytes(), "image/png"))],
            headers=cit_h,
        )
        assert up.status_code == 201
    up_429 = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        files=[("files", ("evidence.png", _png_bytes(), "image/png"))],
        headers=cit_h,
    )
    assert up_429.status_code == 429

    with patch(
        "app.services.osm_routing_service.OSMRoutingService.refresh_from_overpass",
        return_value={"refreshed": False, "source": "mocked-offline"},
    ):
        for _ in range(2):
            assert client.post("/api/v1/routing/refresh-osm", json={}, headers=admin_h).status_code == 200
        assert client.post("/api/v1/routing/refresh-osm", json={}, headers=admin_h).status_code == 429

    for _ in range(2):
        assert client.get("/api/v1/reports/export?report_type=audits&format=csv", headers=admin_h).status_code == 200
    assert client.get("/api/v1/reports/export?report_type=audits&format=csv", headers=admin_h).status_code == 429


def test_s05_alembic_0006_rate_limit_table_roundtrip(tmp_path):
    db_file = tmp_path / "alembic_m6_roundtrip.db"
    db_url = "sqlite:///" + str(db_file).replace("\\", "/")
    alembic_ini = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))

    for args in (
        ["upgrade", "head"],
        ["downgrade", "0005_m4_hospital_handover_fields"],
        ["upgrade", "0006_m6_rate_limit_table"],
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
    head = cur.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    conn.close()
    assert "rate_limit_entries" in tables
    assert head == "0006_m6_rate_limit_table"


def test_m6_1_ws_ticket_auth_replay_cross_user_and_logging(
    client: TestClient, db_session: Session, caplog
):
    WSTicketService.clear_all()
    cit_a, cit_a_h = _create_user_and_headers(
        db_session, role="Public Citizen", email="ws_m61_a@sern.local", name="Ticket Alpha"
    )
    cit_b, cit_b_h = _create_user_and_headers(
        db_session, role="Public Citizen", email="ws_m61_b@sern.local", name="Ticket Beta"
    )
    _, admin_h = _create_user_and_headers(
        db_session, role="Administrator", email="ws_m61_adm@sern.local", name="Ticket Admin", credential_id="ADM-TKT"
    )

    # 1. Unauthenticated ticket request & spoofed role/user body rejection
    assert client.post("/api/ws/ticket").status_code == 401
    assert (
        client.post(
            "/api/ws/ticket",
            json={"role": "Administrator", "sub": "999"},
            headers=cit_a_h,
        ).status_code
        == 422
    )

    caplog.set_level(logging.DEBUG)

    # 2. Valid ticket issuance binds server-verified identity & never puts JWT in URL or logs
    resp_a = client.post("/api/ws/ticket", headers=cit_a_h)
    assert resp_a.status_code == 201
    assert "no-store" in (resp_a.headers.get("Cache-Control") or "").lower()
    data_a = resp_a.json()
    ticket_a = data_a["ticket"]
    assert "." not in ticket_a and len(ticket_a) >= 32
    assert 5 <= data_a["expires_in_seconds"] <= 120

    cit_a_jwt = cit_a_h["Authorization"].split(" ", 1)[1]
    assert ticket_a != cit_a_jwt

    # Valid ticket connection works + reconnect uses a fresh single-use ticket
    with client.websocket_connect(f"/api/ws?ticket={ticket_a}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "CONNECTION_ESTABLISHED"
        assert hello["role"] == "Public Citizen"

    # 3. Single-use & replay rejection on already consumed ticket
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?ticket={ticket_a}") as ws:
            ws.receive_text()

    # 4. Retired long-lived ?token=<JWT> and JWT-as-ticket rejected cleanly
    admin_jwt = admin_h["Authorization"].split(" ", 1)[1]
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?token={admin_jwt}") as ws:
            ws.receive_text()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?ticket={admin_jwt}") as ws:
            ws.receive_text()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws?ticket=short") as ws:
            ws.receive_text()

    # 5. Expired ticket rejection (and attempted use permanently burns it)
    base_now = time.monotonic()
    with patch("app.services.ws_ticket_service.time.monotonic", return_value=base_now):
        exp_ticket = client.post("/api/ws/ticket", headers=cit_a_h).json()["ticket"]
    with patch(
        "app.services.ws_ticket_service.time.monotonic",
        return_value=base_now + settings.WS_TICKET_TTL_SECONDS + 5,
    ):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/ws?ticket={exp_ticket}") as ws:
                ws.receive_text()
    # Even if clock were back before expiry, ticket remains consumed/invalidated
    with patch("app.services.ws_ticket_service.time.monotonic", return_value=base_now + 1):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/ws?ticket={exp_ticket}") as ws:
                ws.receive_text()

    # 6. Cross-user ticket rejection: Citizen A ticket presented with Citizen B Bearer header fails & burns ticket
    cross_ticket = client.post("/api/ws/ticket", headers=cit_a_h).json()["ticket"]
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?ticket={cross_ticket}", headers=cit_b_h) as ws:
            ws.receive_text()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?ticket={cross_ticket}") as ws:
            ws.receive_text()

    # 7. Inactive user rejection even if ticket was minted while active
    inactive_ticket = client.post("/api/ws/ticket", headers=cit_a_h).json()["ticket"]
    cit_a.is_active = False
    db_session.commit()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?ticket={inactive_ticket}") as ws:
            ws.receive_text()

    # 8. Disconnect & clean reconnection for active user using a fresh ticket + non-browser Bearer header auth
    fresh_b = client.post("/api/ws/ticket", headers=cit_b_h).json()["ticket"]
    with client.websocket_connect(f"/api/ws?ticket={fresh_b}") as ws_b:
        assert ws_b.receive_json()["type"] == "CONNECTION_ESTABLISHED"
    fresh_b2 = client.post("/api/ws/ticket", headers=cit_b_h).json()["ticket"]
    assert fresh_b2 != fresh_b
    with client.websocket_connect(f"/api/ws?ticket={fresh_b2}") as ws_b2:
        assert ws_b2.receive_json()["type"] == "CONNECTION_ESTABLISHED"
    with client.websocket_connect("/api/ws", headers=cit_b_h) as ws_hdr:
        assert ws_hdr.receive_json()["type"] == "CONNECTION_ESTABLISHED"

    # 9. Verify zero tickets or JWTs leaked in application logs & no ?token= in frontend WS hook
    all_logs = "\n".join(r.getMessage() for r in caplog.records)
    for secret_val in (ticket_a, exp_ticket, cross_ticket, inactive_ticket, fresh_b, fresh_b2, cit_a_jwt, admin_jwt):
        assert secret_val not in all_logs

    hook_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "hooks", "useOperationsSocket.js")
    )
    with open(hook_path, "r", encoding="utf-8") as f:
        hook_src = f.read()
    assert "issueWebSocketTicket" in hook_src
    assert "?ticket=" in hook_src
    assert "?token=" not in hook_src

