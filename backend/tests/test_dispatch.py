import pytest
from unittest.mock import patch
from app.services.ml_service import MLService
from tests.conftest import MockPredictor
from tests.test_accidents import sample_sensor_payload


def setup_emergency_with_client(admin_client, lat=12.9716, lon=77.5946):
    mock_svc = MLService(predictor_instance=MockPredictor(detected=True, probability=0.85))
    with patch("app.routes.accidents.ml_service", mock_svc):
        payload = sample_sensor_payload()
        payload["latitude"] = lat
        payload["longitude"] = lon
        acc_resp = admin_client.post("/api/accidents", json=payload)
        acc_id = acc_resp.json()["id"]

        val_resp = admin_client.post(f"/api/accidents/{acc_id}/validate", json={"confirmed": True})
        em_id = val_resp.json()["emergency"]["id"]
        inc_items = admin_client.get("/api/v1/incidents").json().get("items", [])
        matching = next((item for item in inc_items if item.get("emergency_id") == em_id), None)
        if matching and matching.get("status") == "VERIFIED":
            approve_resp = admin_client.post(
                f"/api/v1/incidents/{matching['id']}/approve-dispatch",
                json={"notes": "Explicit Admin dispatch approval"},
            )
            assert approve_resp.status_code == 200
        return em_id


def test_nearest_ambulance_selection(admin_client):
    """
    Verify legacy direct Haversine /dispatch is retired (410 Gone) while explicit
    unit assignment + road-network preview work safely.
    """
    em_id = setup_emergency_with_client(admin_client, lat=12.9716, lon=77.5946)

    amb1 = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-01-NEAR",
        "latitude": 12.9750,
        "longitude": 77.5980,
        "status": "AVAILABLE"
    }).json()

    admin_client.post("/api/ambulances", json={
        "registration_number": "KA-01-FAR",
        "latitude": 13.1000,
        "longitude": 77.7000,
        "status": "AVAILABLE"
    })

    # Legacy auto-dispatch endpoint permanently retired
    legacy_resp = admin_client.post(f"/api/emergencies/{em_id}/dispatch")
    assert legacy_resp.status_code == 410

    # Explicit v1 assignment succeeds cleanly
    assign_resp = admin_client.post("/api/v1/assignments", json={
        "emergency_id": em_id,
        "ambulance_id": amb1["id"],
    })
    assert assign_resp.status_code == 201
    data = assign_resp.json()
    assert data["ambulance_id"] == amb1["id"]
    assert data["emergency_status"] == "DISPATCHED"
    assert data["status"] == "ACTIVE"
    assert admin_client.get(f"/api/ambulances/{amb1['id']}").json()["status"] == "ASSIGNED"


def test_no_available_ambulance_handling(admin_client):
    """Test legacy /dispatch rejection (410) and explicit unavailable ambulance guard on v1 assignment."""
    em_id = setup_emergency_with_client(admin_client)

    assert admin_client.post(f"/api/emergencies/{em_id}/dispatch").status_code == 410

    unavail_amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-UNAVAIL-1",
        "latitude": 12.9750,
        "longitude": 77.5980,
        "status": "UNAVAILABLE"
    }).json()
    resp = admin_client.post("/api/v1/assignments", json={
        "emergency_id": em_id,
        "ambulance_id": unavail_amb["id"],
    })
    assert resp.status_code == 409

    em = admin_client.get(f"/api/emergencies/{em_id}").json()
    assert em["status"] == "PENDING"
    assert em["assigned_ambulance_id"] is None


def test_prevent_double_assignment(admin_client):
    """Test that an ambulance cannot be assigned to two active emergencies simultaneously."""
    em1 = setup_emergency_with_client(admin_client, lat=12.9716, lon=77.5946)
    em2 = setup_emergency_with_client(admin_client, lat=12.9720, lon=77.5950)

    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-ONLY-ONE",
        "latitude": 12.9718,
        "longitude": 77.5948,
        "status": "AVAILABLE"
    }).json()

    disp1 = admin_client.post("/api/v1/assignments", json={
        "emergency_id": em1,
        "ambulance_id": amb["id"],
    })
    assert disp1.status_code == 201
    assert disp1.json()["ambulance_id"] == amb["id"]

    disp2 = admin_client.post("/api/v1/assignments", json={
        "emergency_id": em2,
        "ambulance_id": amb["id"],
    })
    assert disp2.status_code == 409


def test_dispatch_contention_preventing_reassignment(admin_client):
    """
    Issue 2 Regression Test:
    Verify sequential assignment contention leaves only one active assignment and rejects reuse.
    """
    em1 = setup_emergency_with_client(admin_client, lat=12.9716, lon=77.5946)
    em2 = setup_emergency_with_client(admin_client, lat=12.9718, lon=77.5948)

    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-01-ATOMIC-1",
        "latitude": 12.9717,
        "longitude": 77.5947,
        "status": "AVAILABLE"
    }).json()

    disp1 = admin_client.post("/api/v1/assignments", json={"emergency_id": em1, "ambulance_id": amb["id"]})
    assert disp1.status_code == 201
    assert disp1.json()["ambulance_id"] == amb["id"]
    assert disp1.json()["emergency_status"] == "DISPATCHED"

    disp2 = admin_client.post("/api/v1/assignments", json={"emergency_id": em2, "ambulance_id": amb["id"]})
    assert disp2.status_code == 409

    disp1_retry = admin_client.post("/api/v1/assignments", json={"emergency_id": em1, "ambulance_id": amb["id"]})
    assert disp1_retry.status_code == 409

    em2_data = admin_client.get(f"/api/emergencies/{em2}").json()
    assert em2_data["status"] == "PENDING"
    assert em2_data["assigned_ambulance_id"] is None

    all_emergencies = admin_client.get("/api/emergencies").json()
    assigned_count = sum(1 for e in all_emergencies if e.get("assigned_ambulance_id") == amb["id"])
    assert assigned_count == 1


def test_dispatch_notification_transaction_boundary(admin_client, db_session):
    """
    Verify transaction boundary:
    1. A notification recorded during explicit assignment is persisted after commit.
    2. A failed commit rolls back notifications, assignments, and ambulance availability cleanly.
    """
    from app.models.notification import Notification
    from app.models.assignment import Assignment

    em_id = setup_emergency_with_client(admin_client, lat=12.9716, lon=77.5946)

    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-01-TX-TEST",
        "latitude": 12.9720,
        "longitude": 77.5950,
        "status": "AVAILABLE"
    }).json()

    with patch.object(db_session, "commit", side_effect=RuntimeError("Simulated database failure during commit")):
        fail_resp = admin_client.post("/api/v1/assignments", json={"emergency_id": em_id, "ambulance_id": amb["id"]})
        assert fail_resp.status_code >= 400

    notifications = db_session.query(Notification).filter(Notification.emergency_id == em_id).all()
    assert len(notifications) == 0

    assignments = db_session.query(Assignment).filter(Assignment.emergency_id == em_id).all()
    assert len(assignments) == 0

    amb_check = admin_client.get(f"/api/ambulances/{amb['id']}").json()
    assert amb_check["status"] == "AVAILABLE"

    success_resp = admin_client.post("/api/v1/assignments", json={"emergency_id": em_id, "ambulance_id": amb["id"]})
    assert success_resp.status_code == 201
    assert success_resp.json()["emergency_status"] == "DISPATCHED"

    committed_notifs = db_session.query(Notification).filter(Notification.emergency_id == em_id).all()
    assert len(committed_notifs) >= 1
    assert committed_notifs[0].notification_type == "AMBULANCE_ASSIGNMENT"
    assert committed_notifs[0].is_simulated is True
    assert "AMB-" in committed_notifs[0].recipient or "KA-01-TX-TEST" in committed_notifs[0].recipient

