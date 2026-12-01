import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.services.ml_service import MLService
from tests.conftest import MockPredictor


def test_legacy_otp_endpoints_retired(client: TestClient):
    """Legacy OTP endpoints are permanently disabled (410 Gone) to prevent privilege escalation."""
    send_resp = client.post(
        "/api/auth/send-otp",
        json={
            "phone": "9876543210",
            "email": "test@domain.com",
            "purpose": "TEST_LOGIN",
        },
    )
    assert send_resp.status_code == 410

    verify_resp = client.post(
        "/api/auth/verify-otp",
        json={
            "identifier": "9876543210",
            "otp": "123456",
            "role": "Administrator",
        },
    )
    assert verify_resp.status_code == 410
    assert "token" not in verify_resp.json()


def test_dashboard_reset_to_zero(admin_client: TestClient):
    sample_sensor = {
        "gsensor": [[10.0, 20.0, 30.0], [15.0, 25.0, 35.0]],
        "gyro": [[1.0, 2.0, 3.0], [1.5, 2.5, 3.5]],
        "gps_speed": [50.0, 10.0],
        "vehiclesize": "car",
        "gyro_is_hd": True,
    }
    create_resp = admin_client.post(
        "/api/accidents",
        json={
            "latitude": 12.9716,
            "longitude": 77.5946,
            "vehicle_size": "car",
            "gyro_is_hd": True,
            "sensor_data": sample_sensor,
        },
    )
    assert create_resp.status_code == 201

    accidents_list = admin_client.get("/api/accidents").json()
    assert len(accidents_list) > 0

    reset_resp = admin_client.post("/api/accidents/reset")
    assert reset_resp.status_code == 410
    assert "retired" in reset_resp.json()["detail"].lower()

    # Verify destructive wipe did NOT remove registered accident record
    still_accidents = admin_client.get("/api/accidents").json()
    assert len(still_accidents) == 1


def test_auth_token_issuance_requires_valid_login(client: TestClient):
    """Citizen JWT issuance happens only through register/login; legacy verify-otp returns 410."""
    legacy_resp = client.post(
        "/api/auth/verify-otp",
        json={
            "identifier": "9812345678",
            "otp": "000000",
            "role": "Ambulance Staff",
            "name": "Rajesh Kumar",
        },
    )
    assert legacy_resp.status_code == 410

    citizen_email = f"jwt_citizen_{uuid.uuid4().hex[:8]}@sern.gov.in"
    reg_resp = client.post(
        "/api/auth/register",
        json={
            "name": "Citizen Token User",
            "email": citizen_email,
            "password": "TokenPassword!123",
        },
    )
    assert reg_resp.status_code == 201
    res_data = reg_resp.json()
    assert "token" in res_data
    assert len(res_data["token"].split(".")) == 3
    assert res_data["user"]["role"] == "Public Citizen"


def test_ws_http_probe(client: TestClient):
    resp = client.get("/api/ws")
    assert resp.status_code == 200
    assert resp.json()["status"] == "online"
    assert resp.json()["auth_required"] is True


def test_dispatched_to_at_scene_transition(admin_client: TestClient):
    amb = admin_client.post(
        "/api/ambulances",
        json={
            "registration_number": f"KA-RST-{uuid.uuid4().hex[:4]}",
            "latitude": 12.9718,
            "longitude": 77.5948,
            "status": "AVAILABLE",
        },
    ).json()

    mock_svc = MLService(predictor_instance=MockPredictor(detected=True, probability=0.89))
    with patch("app.routes.accidents.ml_service", mock_svc):
        acc_res = admin_client.post(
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

        blocked = admin_client.post(
            f"/api/accidents/{acc_res['id']}/validate",
            json={
                "confirmed": True,
                "validation_notes": "Test crash",
                "auto_dispatch": True,
            },
        )
        assert blocked.status_code == 409

        val_res = admin_client.post(
            f"/api/accidents/{acc_res['id']}/validate",
            json={"confirmed": True, "validation_notes": "Test crash"},
        ).json()

    em_id = val_res["emergency"]["id"]
    assert val_res["emergency"]["status"] == "PENDING"

    inc_items = admin_client.get("/api/v1/incidents").json().get("items", [])
    linked_inc = next(item for item in inc_items if item.get("emergency_id") == em_id)
    assert admin_client.post(
        f"/api/v1/incidents/{linked_inc['id']}/approve-dispatch",
        json={"notes": "Explicit Admin dispatch approval"},
    ).status_code == 200

    assign_res = admin_client.post(
        "/api/v1/assignments",
        json={"emergency_id": em_id, "ambulance_id": amb["id"]},
    )
    assert assign_res.status_code == 201
    assert assign_res.json()["emergency_status"] == "DISPATCHED"

    transition_res = admin_client.patch(
        f"/api/emergencies/{em_id}/status",
        json={"status": "AT_SCENE"},
    )
    assert transition_res.status_code == 200
    assert transition_res.json()["status"] == "AT_SCENE"


def test_user_register_and_login_flow(client: TestClient):
    test_email = f"citizen_{uuid.uuid4().hex[:8]}@sern.gov.in"
    test_password = "SecurePassword123!"

    # Uniform 401 prevents account enumeration between missing emails and bad passwords
    unregistered_login = client.post(
        "/api/auth/login",
        json={"email": test_email, "password": test_password},
    )
    assert unregistered_login.status_code == 401
    assert unregistered_login.json()["detail"] == "Invalid email or password."

    reg_resp = client.post(
        "/api/auth/register",
        json={"name": "Aarav Nair", "email": test_email, "password": test_password},
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["success"] is True
    assert "token" in reg_data
    assert reg_data["user"]["email"] == test_email
    assert reg_data["user"]["role"] == "Public Citizen"

    dup_resp = client.post(
        "/api/auth/register",
        json={
            "name": "Aarav Nair",
            "email": test_email,
            "password": test_password,
            "role": "Public Citizen",
        },
    )
    assert dup_resp.status_code == 409

    bad_pass_login = client.post(
        "/api/auth/login",
        json={"email": test_email, "password": "WrongPassword!"},
    )
    assert bad_pass_login.status_code == 401
    assert bad_pass_login.json()["detail"] == unregistered_login.json()["detail"]

    good_login = client.post(
        "/api/auth/login",
        json={"email": test_email, "password": test_password},
    )
    assert good_login.status_code == 200
    login_data = good_login.json()
    assert login_data["success"] is True
    assert "token" in login_data
    assert login_data["user"]["email"] == test_email
    assert login_data["user"]["role"] == "Public Citizen"


def test_role_based_authorization_citizen_forbidden(client: TestClient):
    from app.routes.auth import create_access_token

    citizen_token = create_access_token({"sub": "999", "email": "citizen@test.com", "role": "Public Citizen"})
    headers = {"Authorization": f"Bearer {citizen_token}"}

    preempt_resp = client.post(
        "/api/traffic/preempt",
        json={"intersection_id": "INT-01", "action": "TOGGLE"},
        headers=headers,
    )
    assert preempt_resp.status_code == 403
    assert "Access denied" in preempt_resp.json()["detail"]

    dispatch_resp = client.post("/api/emergencies/1/dispatch", headers=headers)
    assert dispatch_resp.status_code == 403
    assert "Access denied" in dispatch_resp.json()["detail"]
