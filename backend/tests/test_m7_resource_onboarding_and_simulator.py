import pytest
from sqlalchemy.orm import Session

from app.models.accident import Accident
from app.models.assignment import Assignment
from app.models.audit_log import AuditLog
from app.models.emergency import Emergency
from app.models.incident import Incident
from app.models.notification import Notification
from app.models.user import User
from app.services.ml_service import MLServiceError, ml_service
from app.services.notification_service import NotificationService
from app.utils.passwords import hash_password
from tests.conftest import make_auth_headers


def _create_user(db: Session, *, email: str, role: str, name: str, credential_id: str) -> User:
    u = User(
        name=name,
        email=email,
        password_hash=hash_password("StrongTestPass!2026"),
        role=role,
        credential_id=credential_id,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def test_part_a_ambulance_onboarding_coordination_and_dispatch_eligibility(client, db_session, admin_headers):
    amb_user = _create_user(
        db_session,
        email="amb.onboard@sern.local",
        role="Ambulance Staff",
        name="Onboard Paramedic",
        credential_id="AMB-NEW-01",
    )
    amb_headers = make_auth_headers(
        role="Ambulance Staff",
        sub=str(amb_user.id),
        email=amb_user.email,
        name=amb_user.name,
        credential_id=amb_user.credential_id,
    )

    # 1. Ambulance Staff submits registration request (RAPID_RESPONSE)
    req_payload = {
        "registration_number": "KA-01-RR-9901",
        "ambulance_code": "AMB-NEW-01",
        "vehicle_type": "RAPID_RESPONSE",
        "base_location": "Indiranagar EMS Hub",
        "latitude": 12.9784,
        "longitude": 77.6408,
        "contact_details": "+91-80-55550101",
        "supporting_info": "ALS/Trauma kit verified",
    }
    res = client.post("/api/v1/ambulances/requests", json=req_payload, headers=amb_headers)
    assert res.status_code == 201, res.text
    amb = res.json()
    amb_id = amb["id"]
    assert amb["approval_status"] == "SUBMITTED"
    assert amb["is_active"] is False
    assert amb["status"] == "OUT_OF_SERVICE"

    # Duplicate registration number or unit code rejected
    dup_res = client.post("/api/v1/ambulances/requests", json=req_payload, headers=amb_headers)
    assert dup_res.status_code == 409

    # Unauthorized self-approval rejected
    unauth_app = client.post(
        f"/api/v1/resource-requests/AMBULANCE/{amb_id}/review",
        json={"approval_status": "APPROVED", "reason": "Self approve"},
        headers=amb_headers,
    )
    assert unauth_app.status_code == 403

    # 2. Admin lists pending requests & requests more information
    list_res = client.get(
        "/api/v1/resource-requests?resource_type=AMBULANCE&approval_status=SUBMITTED",
        headers=admin_headers,
    )
    assert list_res.status_code == 200
    assert any(item["resource_id"] == amb_id for item in list_res.json()["items"])

    more_info_res = client.post(
        f"/api/v1/resource-requests/AMBULANCE/{amb_id}/review",
        json={"approval_status": "MORE_INFORMATION_REQUESTED", "reason": "Provide crew license ID."},
        headers=admin_headers,
    )
    assert more_info_res.status_code == 200
    assert more_info_res.json()["approval_status"] == "MORE_INFORMATION_REQUESTED"

    # Ambulance Staff receives notification and responds
    notif_res = client.get("/api/v1/notifications", headers=amb_headers)
    assert notif_res.status_code == 200
    assert any("MORE_INFORMATION_REQUESTED" in n["notification_type"] for n in notif_res.json()["items"])

    reply_res = client.post(
        f"/api/v1/resource-requests/AMBULANCE/{amb_id}/respond-info",
        json={"response_note": "Crew license KA-EMS-4421 attached.", "supporting_info": "License KA-EMS-4421"},
        headers=amb_headers,
    )
    assert reply_res.status_code == 200
    assert reply_res.json()["approval_status"] == "PENDING_REVIEW"

    # 3. Admin approves and associates staff (approval != operational availability)
    app_res = client.post(
        f"/api/v1/resource-requests/AMBULANCE/{amb_id}/review",
        json={"approval_status": "APPROVED", "reason": "Vehicle and crew verified."},
        headers=admin_headers,
    )
    assert app_res.status_code == 200
    detail = app_res.json()
    assert detail["approval_status"] == "APPROVED"
    assert detail["is_active"] is True
    assert detail["operational_status"] == "OUT_OF_SERVICE"
    assert len(detail["events"]) >= 4

    bind_res = client.post(
        f"/api/v1/ambulances/{amb_id}/assign-staff",
        json={"user_id": amb_user.id},
        headers=admin_headers,
    )
    assert bind_res.status_code == 200
    assert bind_res.json()["assigned_staff_user_id"] == amb_user.id

    # Approved unit reports GPS & operational availability independently
    gps_res = client.patch(
        f"/api/v1/ambulances/{amb_id}/location",
        json={"latitude": 12.9785, "longitude": 77.6409},
        headers=amb_headers,
    )
    assert gps_res.status_code == 200
    assert gps_res.json()["location_freshness"] == "CURRENT"

    avail_res = client.patch(
        f"/api/v1/ambulances/{amb_id}/status",
        json={"status": "AVAILABLE", "notes": "Shift ready"},
        headers=amb_headers,
    )
    assert avail_res.status_code == 200
    assert avail_res.json()["status"] == "AVAILABLE"

    # Audit logs recorded every step
    actions = {
        row.action
        for row in db_session.query(AuditLog).filter(AuditLog.entity_type == "ambulance", AuditLog.entity_id == amb_id).all()
    }
    assert {
        "AMBULANCE_ONBOARDING_SUBMITTED",
        "AMBULANCE_MORE_INFORMATION_REQUESTED",
        "AMBULANCE_MORE_INFO_SUBMITTED",
        "AMBULANCE_APPROVED",
        "AMBULANCE_STAFF_ASSIGNED",
    }.issubset(actions)


def test_part_a_hospital_onboarding_rejection_and_capacity_gate(client, db_session, admin_headers, citizen_headers):
    hosp_user = _create_user(
        db_session,
        email="hosp.onboard@sern.local",
        role="Hospital Staff",
        name="Dr. Asha Rao",
        credential_id="HOSP-NEW-01",
    )
    hosp_headers = make_auth_headers(
        role="Hospital Staff",
        sub=str(hosp_user.id),
        email=hosp_user.email,
        name=hosp_user.name,
        credential_id=hosp_user.credential_id,
    )

    hosp_payload = {
        "hospital_code": "HOSP-NEW-01",
        "name": "Metro Trauma Hospital",
        "address": "100 MG Road, Bengaluru",
        "latitude": 12.9756,
        "longitude": 77.6066,
        "contact_information": "+91-80-44440000",
        "representative_name": "Dr. Asha Rao",
        "facilities": ["EMERGENCY", "TRAUMA", "ICU"],
        "general_beds_total": 30,
        "general_beds_available": 15,
        "icu_beds_total": 10,
        "icu_beds_available": 5,
        "trauma_capacity_total": 5,
        "trauma_capacity_available": 3,
        "supporting_info": "Level 1 Trauma Center",
    }
    res = client.post("/api/v1/hospitals/requests", json=hosp_payload, headers=hosp_headers)
    assert res.status_code == 201, res.text
    hosp_id = res.json()["id"]
    assert res.json()["approval_status"] == "SUBMITTED"
    assert res.json()["is_active"] is False

    # Duplicate hospital code rejected
    assert client.post("/api/v1/hospitals/requests", json=hosp_payload, headers=hosp_headers).status_code == 409

    # Citizen & Hospital Staff cannot approve
    assert (
        client.post(
            f"/api/v1/resource-requests/HOSPITAL/{hosp_id}/review",
            json={"approval_status": "APPROVED"},
            headers=citizen_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/resource-requests/HOSPITAL/{hosp_id}/review",
            json={"approval_status": "APPROVED"},
            headers=hosp_headers,
        ).status_code
        == 403
    )

    # Unapproved hospital cannot publish operational capacity
    cap_before = client.patch(
        f"/api/v1/hospitals/{hosp_id}/capacity",
        json={
            "general_beds_total": 30,
            "general_beds_available": 10,
            "icu_beds_total": 10,
            "icu_beds_available": 4,
            "trauma_capacity_total": 5,
            "trauma_capacity_available": 2,
            "availability_status": "OPEN",
        },
        headers=hosp_headers,
    )
    assert cap_before.status_code == 409

    # Rejection without reason fails
    bad_rej = client.post(
        f"/api/v1/resource-requests/HOSPITAL/{hosp_id}/review",
        json={"approval_status": "REJECTED", "reason": "no"},
        headers=admin_headers,
    )
    assert bad_rej.status_code == 400

    # Admin approves and associates staff
    app_res = client.post(
        f"/api/v1/resource-requests/HOSPITAL/{hosp_id}/review",
        json={"approval_status": "APPROVED", "reason": "Trauma credentials verified."},
        headers=admin_headers,
    )
    assert app_res.status_code == 200
    assert app_res.json()["is_active"] is True

    bind_res = client.post(
        f"/api/v1/hospitals/{hosp_id}/assign-staff",
        json={"user_id": hosp_user.id},
        headers=admin_headers,
    )
    assert bind_res.status_code == 200
    assert bind_res.json()["registered_by_user_id"] == hosp_user.id

    # Approved hospital can now publish live capacity
    cap_after = client.patch(
        f"/api/v1/hospitals/{hosp_id}/capacity",
        json={
            "general_beds_total": 30,
            "general_beds_available": 14,
            "icu_beds_total": 10,
            "icu_beds_available": 4,
            "trauma_capacity_total": 5,
            "trauma_capacity_available": 2,
            "availability_status": "OPEN",
            "note": "Shift verified",
        },
        headers=hosp_headers,
    )
    assert cap_after.status_code == 200
    assert cap_after.json()["availability_status"] == "OPEN"
    assert cap_after.json()["capacity_freshness"] == "CURRENT"


def test_part_b_standalone_ai_simulator_zero_db_mutations(client, db_session, admin_headers, citizen_headers, monkeypatch):
    normal_sensor = {
        "gsensor": [[0.02, 0.01, 0.98], [0.03, -0.02, 1.01], [0.01, 0.02, 0.99]],
        "gyro": [[0.01, 0.0, 0.01], [0.02, 0.01, 0.0], [0.01, -0.01, 0.01]],
        "gps_speed": [48.0, 49.0, 50.0],
        "vehiclesize": "car",
        "gyro_is_hd": False,
    }
    base_payload = {
        "latitude": 12.9716,
        "longitude": 77.5946,
        "scenario_name": "Normal Smooth Driving",
        "sensor_data": normal_sensor,
    }

    # Unauthorized non-admin cannot run simulator
    assert client.post("/api/v1/ml/simulate", json=base_payload, headers=citizen_headers).status_code == 403

    # Invalid coordinates rejected
    assert client.post("/api/v1/ml/simulate", json={**base_payload, "latitude": 120.0}, headers=admin_headers).status_code == 422

    external_calls = []
    monkeypatch.setattr(NotificationService, "_send_twilio_sms", lambda *a, **kw: external_calls.append(("sms", a)))
    monkeypatch.setattr(NotificationService, "_send_fcm_push", lambda *a, **kw: external_calls.append(("fcm", a)))

    scenarios = {
        "Severe High-Speed Collision": (
            True,
            "Accident Risk",
            {
                "gsensor": [[0.1, 0.0, 1.0], [4.8, -3.5, 2.2], [7.9, -6.2, 3.4], [6.1, -4.8, 2.6], [0.8, -0.5, 1.1]],
                "gyro": [[0.02, 0.01, 0.02], [3.5, -2.8, 4.1], [6.2, -5.1, 7.4], [4.0, -3.2, 4.8], [0.1, 0.05, 0.05]],
                "gps_speed": [95.0, 65.0, 22.0, 5.0, 0.0],
                "vehiclesize": "car",
                "gyro_is_hd": True,
            },
        ),
        "Rollover Crash": (
            True,
            "Accident Risk",
            {
                "gsensor": [[0.1, 0.0, 1.0], [3.2, 4.5, 0.3], [5.8, 7.4, -0.9], [4.9, 6.2, -0.6], [1.2, 2.1, 0.2]],
                "gyro": [[0.1, 0.1, 0.1], [5.4, 6.1, 4.9], [8.5, 9.2, 7.8], [6.8, 7.1, 6.0], [1.5, 1.8, 1.2]],
                "gps_speed": [72.0, 54.0, 31.0, 12.0, 0.0],
                "vehiclesize": "suv",
                "gyro_is_hd": True,
            },
        ),
        "Normal Smooth Driving": (False, "Normal Driving", normal_sensor),
        "Sudden Hard Braking (Near-Miss)": (
            False,
            "Normal Driving",
            {
                "gsensor": [[0.05, 0.01, 0.99], [-0.65, 0.03, 0.98], [-0.85, 0.04, 0.97], [-0.72, 0.02, 0.99], [-0.15, 0.01, 1.0]],
                "gyro": [[0.02, 0.01, 0.01], [0.08, -0.05, 0.04], [0.11, -0.07, 0.05], [0.06, -0.03, 0.02], [0.02, 0.01, 0.01]],
                "gps_speed": [68.0, 52.0, 34.0, 18.0, 4.0],
                "vehiclesize": "car",
                "gyro_is_hd": True,
            },
        ),
    }

    # Run all four scenarios twice repeatedly without creating any operational DB records
    for _ in range(2):
        for name, (expected_detected, expected_label, sensor) in scenarios.items():
            res = client.post(
                "/api/v1/ml/simulate",
                json={
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                    "scenario_name": name,
                    "sensor_data": sensor,
                },
                headers=admin_headers,
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["advisory_only"] is True
            assert body["simulated"] is True
            assert body["operational_records_created"] is False
            assert body["accident_detected"] is expected_detected
            assert body["prediction_label"] == expected_label
            assert 0.0 <= body["accident_probability"] <= 1.0
            assert body["model_threshold"] > 0

    assert db_session.query(Accident).count() == 0
    assert db_session.query(Incident).count() == 0
    assert db_session.query(Emergency).count() == 0
    assert db_session.query(Assignment).count() == 0
    assert db_session.query(Notification).count() == 0
    assert external_calls == []

    # Model failure degrades safely with 400
    monkeypatch.setattr(ml_service, "predict", lambda *_: (_ for _ in ()).throw(MLServiceError("Model offline")))
    fail_res = client.post("/api/v1/ml/simulate", json=base_payload, headers=admin_headers)
    assert fail_res.status_code == 400
    assert "ML simulation failed" in fail_res.json()["detail"]


def test_part_b_incident_queue_ml_advisory_attaches_without_duplication(client, db_session, admin_headers, citizen_headers):
    # Create an existing citizen-reported incident
    cit_res = client.post(
        "/api/v1/incidents",
        json={
            "category": "ROAD_CRASH",
            "severity": "HIGH",
            "description": "Two-car collision reported near junction.",
            "latitude": 12.9716,
            "longitude": 77.5946,
        },
        headers=citizen_headers,
    )
    assert cit_res.status_code == 201, cit_res.text
    inc_id = cit_res.json()["id"]

    # Scalar inputs (the previous frontend bug) must still fail strict list validation
    bad_scalar = client.post(
        f"/api/v1/incidents/{inc_id}/ml-advisory",
        json={"gsensor": 2.85, "gyro": 0.62, "gps_speed": 54.0, "vehiclesize": "car", "gyro_is_hd": False},
        headers=admin_headers,
    )
    assert bad_scalar.status_code == 422

    # Valid multi-sample telemetry attaches ML advisory to existing incident
    valid_sensor = {
        "gsensor": [[0.1, 0.0, 1.0], [4.8, -3.5, 2.2], [7.9, -6.2, 3.4], [1.1, -0.4, 1.0]],
        "gyro": [[0.02, 0.01, 0.02], [3.5, -2.8, 4.1], [6.2, -5.1, 7.4], [0.1, 0.05, 0.05]],
        "gps_speed": [85.0, 52.0, 18.0, 0.0],
        "vehiclesize": "car",
        "gyro_is_hd": True,
    }
    adv_res = client.post(
        f"/api/v1/incidents/{inc_id}/ml-advisory",
        json=valid_sensor,
        headers=admin_headers,
    )
    assert adv_res.status_code == 200, adv_res.text
    updated = adv_res.json()
    assert updated["id"] == inc_id
    assert updated["status"] == "PENDING_VERIFICATION"
    assert updated["ml_advisory"] is not None
    assert updated["ml_advisory"]["advisory_only"] is True
    assert updated["ml_advisory"]["accident_prediction"] is True

    # Confirm no duplicate incident or emergency was created
    assert db_session.query(Incident).count() == 1
    assert db_session.query(Emergency).count() == 0

    # Verification remains a separate explicit Administrator action
    ver_res = client.post(
        f"/api/v1/incidents/{inc_id}/verify",
        json={"reason": "Verified by Administrator after reviewing evidence."},
        headers=admin_headers,
    )
    assert ver_res.status_code == 200
    assert ver_res.json()["status"] == "VERIFIED"


def test_part_c_readonly_directories_isolation_and_staff_reassignment(client, db_session, admin_headers, citizen_headers):
    from app.models.ambulance import Ambulance
    from app.models.hospital import Hospital

    # Create two approved hospitals and two approved ambulances
    h1 = Hospital(
        hospital_code="HOSP-NET-1",
        name="Alpha Trauma",
        address="1 Alpha Way",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-11111111",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    h2 = Hospital(
        hospital_code="HOSP-NET-2",
        name="Beta Medical",
        address="2 Beta Way",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-22222222",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    a1 = Ambulance(
        registration_number="KA-01-NET-1",
        ambulance_code="AMB-NET-1",
        vehicle_type="ALS",
        latitude=12.97,
        longitude=77.59,
        status="OUT_OF_SERVICE",
        is_active=True,
        approval_status="APPROVED",
    )
    a2 = Ambulance(
        registration_number="KA-01-NET-2",
        ambulance_code="AMB-NET-2",
        vehicle_type="BLS",
        latitude=12.98,
        longitude=77.60,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    db_session.add_all([h1, h2, a1, a2])
    db_session.commit()
    db_session.refresh(h1)
    db_session.refresh(h2)
    db_session.refresh(a1)
    db_session.refresh(a2)

    hosp_user = _create_user(
        db_session,
        email="hosp.dir@sern.local",
        role="Hospital Staff",
        name="Dr. Network",
        credential_id="HOSP-NET-1",
    )
    amb_user = _create_user(
        db_session,
        email="amb.dir@sern.local",
        role="Ambulance Staff",
        name="Paramedic Network",
        credential_id="AMB-NET-1",
    )

    # Bind staff to h1 and a1
    assert (
        client.post(
            f"/api/v1/hospitals/{h1.id}/assign-staff",
            json={"user_id": hosp_user.id, "reassign": False},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/ambulances/{a1.id}/assign-staff",
            json={"user_id": amb_user.id, "reassign": False},
            headers=admin_headers,
        ).status_code
        == 200
    )

    hosp_headers = make_auth_headers(
        role="Hospital Staff",
        sub=str(hosp_user.id),
        email=hosp_user.email,
        hospital_id=h1.id,
        credential_id="HOSP-NET-1",
    )
    amb_headers = make_auth_headers(
        role="Ambulance Staff",
        sub=str(amb_user.id),
        email=amb_user.email,
        ambulance_id=a1.id,
        credential_id="AMB-NET-1",
    )

    # Read-only directories expose approved resources without private staff fields
    net_res = client.get("/api/v1/hospitals/network", headers=hosp_headers)
    assert net_res.status_code == 200
    net_items = net_res.json()["items"]
    assert len(net_items) == 2
    assert "registered_by_user_id" not in net_items[0]

    fleet_res = client.get("/api/v1/ambulances/fleet", headers=amb_headers)
    assert fleet_res.status_code == 200
    fleet_items = fleet_res.json()["items"]
    assert len(fleet_items) == 2
    assert "assigned_staff_user_id" not in fleet_items[0]

    # Citizen is rejected from both directories
    assert client.get("/api/v1/hospitals/network", headers=citizen_headers).status_code == 403
    assert client.get("/api/v1/ambulances/fleet", headers=citizen_headers).status_code == 403

    # Cross-resource modification rejected by backend (403)
    assert (
        client.patch(
            f"/api/v1/hospitals/{h2.id}/capacity",
            json={
                "general_beds_total": 10,
                "general_beds_available": 5,
                "icu_beds_total": 2,
                "icu_beds_available": 1,
                "trauma_capacity_total": 2,
                "trauma_capacity_available": 1,
                "availability_status": "OPEN",
            },
            headers=hosp_headers,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/ambulances/{a2.id}/status",
            json={"status": "ON_HOLD"},
            headers=amb_headers,
        ).status_code
        == 403
    )

    # Binding already-bound staff without reassign=True fails with 409
    assert (
        client.post(
            f"/api/v1/hospitals/{h2.id}/assign-staff",
            json={"user_id": hosp_user.id, "reassign": False},
            headers=admin_headers,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/ambulances/{a2.id}/assign-staff",
            json={"user_id": amb_user.id, "reassign": False},
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Reassigning with reassign=True transfers cleanly, clears old binding, audits, and notifies
    assert (
        client.post(
            f"/api/v1/hospitals/{h2.id}/assign-staff",
            json={"user_id": hosp_user.id, "reassign": True},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/ambulances/{a2.id}/assign-staff",
            json={"user_id": amb_user.id, "reassign": True},
            headers=admin_headers,
        ).status_code
        == 200
    )
    db_session.refresh(h1)
    db_session.refresh(h2)
    db_session.refresh(a1)
    db_session.refresh(a2)
    assert h1.registered_by_user_id is None and h2.registered_by_user_id == hosp_user.id
    assert a1.assigned_staff_user_id is None and a2.assigned_staff_user_id == amb_user.id
    assert db_session.query(AuditLog).filter(AuditLog.action == "HOSPITAL_STAFF_REASSIGNED").count() == 1
    assert db_session.query(AuditLog).filter(AuditLog.action == "AMBULANCE_STAFF_REASSIGNED").count() == 1


def test_part_g_live_directory_sync_cross_portal_staleness_and_ws_isolation(client, db_session, citizen_headers):
    from datetime import timedelta
    from app.models.ambulance import Ambulance
    from app.models.hospital import Hospital
    from app.services.websocket_manager import ws_manager
    from app.utils.datetime_utils import utc_now

    stale_time = utc_now() - timedelta(hours=6)

    hosp_a = Hospital(
        hospital_code="HOSP-SYNC-A",
        name="Sync Hospital A",
        address="10 Sync Rd",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-33331111",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    hosp_b = Hospital(
        hospital_code="HOSP-SYNC-B",
        name="Sync Hospital B",
        address="20 Sync Rd",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-33332222",
        is_active=True,
        approval_status="APPROVED",
        availability_status="LIMITED",
        general_beds_total=10,
        general_beds_available=2,
        capacity_updated_at=stale_time,
    )
    amb_a = Ambulance(
        registration_number="KA-01-SYNC-1",
        ambulance_code="AMB-SYNC-1",
        vehicle_type="ALS",
        latitude=12.97,
        longitude=77.59,
        status="OUT_OF_SERVICE",
        is_active=True,
        approval_status="APPROVED",
        last_location_at=stale_time,
    )
    db_session.add_all([hosp_a, hosp_b, amb_a])
    db_session.commit()
    db_session.refresh(hosp_a)
    db_session.refresh(hosp_b)
    db_session.refresh(amb_a)

    hosp_a_headers = make_auth_headers(
        role="Hospital Staff",
        sub="9501",
        email="hosp.a@sern.local",
        hospital_id=hosp_a.id,
        credential_id="HOSP-SYNC-A",
    )
    hosp_b_headers = make_auth_headers(
        role="Hospital Staff",
        sub="9502",
        email="hosp.b@sern.local",
        hospital_id=hosp_b.id,
        credential_id="HOSP-SYNC-B",
    )
    amb_a_headers = make_auth_headers(
        role="Ambulance Staff",
        sub="9503",
        email="amb.a@sern.local",
        ambulance_id=amb_a.id,
        credential_id="AMB-SYNC-1",
    )

    # 1. Hospital A publishes new capacity
    pub_res = client.patch(
        f"/api/v1/hospitals/{hosp_a.id}/capacity",
        json={
            "general_beds_total": 40,
            "general_beds_available": 22,
            "icu_beds_total": 12,
            "icu_beds_available": 6,
            "trauma_capacity_total": 6,
            "trauma_capacity_available": 4,
            "availability_status": "OPEN",
            "note": "Live sync test",
        },
        headers=hosp_a_headers,
    )
    assert pub_res.status_code == 200, pub_res.text

    # 2. Hospital B and Ambulance A immediately see ALL approved hospitals (including own) & stale flag for Hospital B
    net_a = client.get("/api/v1/hospitals/network", headers=hosp_a_headers)
    assert net_a.status_code == 200
    by_code_a = {h["hospital_code"]: h for h in net_a.json()["items"]}
    assert by_code_a["HOSP-SYNC-A"]["is_own_hospital"] is True
    assert by_code_a["HOSP-SYNC-B"]["is_own_hospital"] is False

    net_b = client.get("/api/v1/hospitals/network", headers=hosp_b_headers)
    assert net_b.status_code == 200
    by_code_h = {h["hospital_code"]: h for h in net_b.json()["items"]}
    assert by_code_h["HOSP-SYNC-B"]["is_own_hospital"] is True
    assert by_code_h["HOSP-SYNC-A"]["is_own_hospital"] is False
    assert by_code_h["HOSP-SYNC-A"]["availability_status"] == "OPEN"
    assert by_code_h["HOSP-SYNC-A"]["general_beds_available"] == 22
    assert by_code_h["HOSP-SYNC-A"]["capacity_freshness"] == "CURRENT"
    assert by_code_h["HOSP-SYNC-A"]["capacity_updated_at"] is not None
    assert by_code_h["HOSP-SYNC-B"]["is_capacity_stale"] is True
    assert by_code_h["HOSP-SYNC-B"]["capacity_freshness"] == "STALE"

    # Hospital B can update its own capacity too, and both history & audit snapshots are recorded
    from app.models.hospital_capacity_history import HospitalCapacityHistory
    pub_b_res = client.patch(
        f"/api/v1/hospitals/{hosp_b.id}/capacity",
        json={
            "general_beds_total": 10,
            "general_beds_available": 4,
            "icu_beds_total": 2,
            "icu_beds_available": 1,
            "trauma_capacity_total": 2,
            "trauma_capacity_available": 1,
            "availability_status": "LIMITED",
            "note": "Hospital B own update",
        },
        headers=hosp_b_headers,
    )
    assert pub_b_res.status_code == 200
    assert db_session.query(HospitalCapacityHistory).filter(HospitalCapacityHistory.hospital_id == hosp_a.id).count() == 1
    assert db_session.query(HospitalCapacityHistory).filter(HospitalCapacityHistory.hospital_id == hosp_b.id).count() == 1
    assert db_session.query(AuditLog).filter(AuditLog.action == "HOSPITAL_CAPACITY_UPDATED").count() == 2

    net_amb = client.get("/api/v1/hospitals/network", headers=amb_a_headers)
    assert net_amb.status_code == 200

    # Hospital B & Ambulance A cannot edit Hospital A
    assert (
        client.patch(
            f"/api/v1/hospitals/{hosp_a.id}/capacity",
            json={
                "general_beds_total": 10,
                "general_beds_available": 1,
                "icu_beds_total": 2,
                "icu_beds_available": 1,
                "trauma_capacity_total": 2,
                "trauma_capacity_available": 1,
                "availability_status": "FULL",
            },
            headers=hosp_b_headers,
        ).status_code
        == 403
    )

    # 3. Ambulance A updates GPS and status -> Hospital B immediately sees fresh GPS & AVAILABLE
    fleet_before = client.get("/api/v1/ambulances/fleet", headers=hosp_b_headers)
    assert fleet_before.status_code == 200
    assert fleet_before.json()["items"][0]["is_location_stale"] is True
    assert fleet_before.json()["items"][0]["location_freshness"] == "STALE"

    assert (
        client.patch(
            f"/api/v1/ambulances/{amb_a.id}/location",
            json={"latitude": 12.972, "longitude": 77.595},
            headers=amb_a_headers,
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/ambulances/{amb_a.id}/status",
            json={"status": "AVAILABLE", "notes": "Live fleet sync"},
            headers=amb_a_headers,
        ).status_code
        == 200
    )

    fleet_after = client.get("/api/v1/ambulances/fleet", headers=hosp_b_headers)
    assert fleet_after.status_code == 200
    item_a = fleet_after.json()["items"][0]
    assert item_a["status"] == "AVAILABLE"
    assert item_a["location_freshness"] == "CURRENT"
    assert item_a["last_location_at"] is not None
    assert item_a["last_updated"] is not None

    # Hospital B cannot edit Ambulance A
    assert (
        client.patch(
            f"/api/v1/ambulances/{amb_a.id}/status",
            json={"status": "ON_HOLD"},
            headers=hosp_b_headers,
        ).status_code
        == 403
    )

    # 4. WebSocket directory events authorized for Hospital & Ambulance Staff, denied for Citizens
    ctx_empty = ws_manager._resolve_event_context(
        db_session, "HOSPITAL_DIRECTORY_UPDATED", {"hospital_id": hosp_a.id}, None
    )
    _, hosp_principal = ws_manager._resolve_connection_principal(
        db_session, {"sub": "9502", "role": "Hospital Staff", "hospital_id": hosp_b.id}
    )
    _, amb_principal = ws_manager._resolve_connection_principal(
        db_session, {"sub": "9503", "role": "Ambulance Staff", "ambulance_id": amb_a.id}
    )
    _, cit_principal = ws_manager._resolve_connection_principal(
        db_session, {"sub": "9101", "role": "Public Citizen"}
    )
    assert ws_manager._is_authorized(db_session, hosp_principal, "HOSPITAL_DIRECTORY_UPDATED", ctx_empty) is True
    assert ws_manager._is_authorized(db_session, amb_principal, "FLEET_DIRECTORY_UPDATED", ctx_empty) is True
    assert ws_manager._is_authorized(db_session, cit_principal, "HOSPITAL_DIRECTORY_UPDATED", ctx_empty) is False
    assert ws_manager._is_authorized(db_session, cit_principal, "FLEET_DIRECTORY_UPDATED", ctx_empty) is False
    assert client.get("/api/v1/ambulances/fleet", headers=citizen_headers).status_code == 403
