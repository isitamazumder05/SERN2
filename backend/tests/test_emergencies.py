from tests.test_dispatch import setup_emergency_with_client


def test_emergency_status_transitions_and_completion(admin_client):
    """
    Test emergency status lifecycle: PENDING -> DISPATCHED -> EN_ROUTE -> AT_SCENE ->
    hospital acceptance + AT_HOSPITAL -> handover COMPLETED.
    Verifies legacy direct /dispatch & /complete are retired (410) and PATCH /status COMPLETED blocked (409).
    """
    em_id = setup_emergency_with_client(admin_client)

    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-05-LIFE",
        "latitude": 12.9700,
        "longitude": 77.5900,
        "status": "AVAILABLE"
    }).json()
    hosp = admin_client.post("/api/hospitals", json={
        "name": "Life Cycle Hospital",
        "address": "15 Life Rd",
        "latitude": 12.9800,
        "longitude": 77.6000,
        "contact_information": "108",
        "is_active": True,
    }).json()

    assert admin_client.post(f"/api/emergencies/{em_id}/dispatch").status_code == 410
    assert admin_client.post("/api/v1/assignments", json={
        "emergency_id": em_id,
        "ambulance_id": amb["id"],
        "hospital_id": hosp["id"],
    }).status_code == 201

    en_route_resp = admin_client.patch(
        f"/api/emergencies/{em_id}/status",
        json={"status": "EN_ROUTE", "notes": "Ambulance rolling out"}
    )
    assert en_route_resp.status_code == 200
    assert en_route_resp.json()["status"] == "EN_ROUTE"
    assert admin_client.get(f"/api/ambulances/{amb['id']}").json()["status"] == "EN_ROUTE"

    scene_resp = admin_client.patch(
        f"/api/emergencies/{em_id}/status",
        json={"status": "AT_SCENE"}
    )
    assert scene_resp.status_code == 200
    assert scene_resp.json()["status"] == "AT_SCENE"
    assert admin_client.get(f"/api/ambulances/{amb['id']}").json()["status"] == "AT_SCENE"

    # Legacy bypasses must stay blocked
    assert admin_client.post(f"/api/emergencies/{em_id}/complete").status_code == 410
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "COMPLETED"}).status_code == 409

    # Proper M4 handover completes mission & releases unit
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "TRANSPORTING"}).status_code == 200
    assert admin_client.post(f"/api/v1/emergencies/{em_id}/hospital-accept", json={"notes": "Accepted"}).status_code == 200
    assert admin_client.patch(f"/api/v1/ambulances/{amb['id']}/status", json={"status": "AT_HOSPITAL"}).status_code == 200
    complete_resp = admin_client.post(f"/api/v1/emergencies/{em_id}/handover", json={"notes": "Handed over safely"})
    assert complete_resp.status_code == 200
    assert complete_resp.json()["emergency_status"] == "COMPLETED"
    assert admin_client.get(f"/api/emergencies/{em_id}").json()["completion_timestamp"] is not None

    amb_after = admin_client.get(f"/api/ambulances/{amb['id']}").json()
    assert amb_after["status"] == "AVAILABLE"


def test_emergency_cancellation(admin_client):
    """Test cancelling an emergency frees the assigned ambulance."""
    em_id = setup_emergency_with_client(admin_client)

    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-06-CANCEL",
        "latitude": 12.9700,
        "longitude": 77.5900,
        "status": "AVAILABLE"
    }).json()

    assert admin_client.post("/api/v1/assignments", json={
        "emergency_id": em_id,
        "ambulance_id": amb["id"],
    }).status_code == 201

    cancel_resp = admin_client.post(f"/api/emergencies/{em_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    assert admin_client.get(f"/api/ambulances/{amb['id']}").json()["status"] == "AVAILABLE"


def test_emergency_hospital_assignment(admin_client):
    """
    Test hospital assignment to an emergency:
    - Verifies hospital reference is set on the emergency
    - Verifies simulated HOSPITAL_ALERT notification is created
    - Verifies non-existent hospital assignment returns 400 Bad Request
    """
    em_id = setup_emergency_with_client(admin_client)

    # Register hospital
    hosp_resp = admin_client.post("/api/hospitals", json={
        "name": "Apollo Emergency Center",
        "address": "154/11 Bannerghatta Main Rd, Bengaluru",
        "latitude": 12.8950,
        "longitude": 77.5980,
        "contact_information": "+91-80-2630-4050",
        "is_active": True
    })
    assert hosp_resp.status_code == 201
    hosp_id = hosp_resp.json()["id"]

    # Assign hospital to emergency
    assign_resp = admin_client.post(
        f"/api/emergencies/{em_id}/assign-hospital",
        json={"hospital_id": hosp_id}
    )
    assert assign_resp.status_code == 200
    em_data = assign_resp.json()
    assert em_data["hospital_id"] == hosp_id
    assert em_data["hospital"] is not None
    assert em_data["hospital"]["id"] == hosp_id
    assert em_data["hospital"]["name"] == "Apollo Emergency Center"

    # Verify notification recorded
    notif_resp = admin_client.get(f"/api/notifications?emergency_id={em_id}")
    assert notif_resp.status_code == 200
    notifs = notif_resp.json()
    hosp_notifs = [n for n in notifs if n["notification_type"] == "HOSPITAL_ALERT"]
    assert len(hosp_notifs) == 1
    assert hosp_notifs[0]["hospital_id"] == hosp_id
    assert hosp_notifs[0]["recipient"] == "Apollo Emergency Center"
    assert hosp_notifs[0]["is_simulated"] is True
    assert hosp_notifs[0]["delivery_status"] == "SIMULATED_DELIVERED"

    # Verify assigning non-existent hospital returns 400
    invalid_assign = admin_client.post(
        f"/api/emergencies/{em_id}/assign-hospital",
        json={"hospital_id": 99999}
    )
    assert invalid_assign.status_code == 400
    assert "not found" in invalid_assign.json()["detail"].lower()


def test_emergencies_query_filter_by_status(admin_client):
    """Test emergency list filtering by status."""
    em1_id = setup_emergency_with_client(admin_client, lat=12.9716, lon=77.5946)
    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-FILTER-1",
        "latitude": 12.9720,
        "longitude": 77.5950,
        "status": "AVAILABLE"
    }).json()
    assert admin_client.post("/api/v1/assignments", json={"emergency_id": em1_id, "ambulance_id": amb["id"]}).status_code == 201
    assert admin_client.patch(f"/api/emergencies/{em1_id}/status", json={"status": "EN_ROUTE"}).status_code == 200

    em2_id = setup_emergency_with_client(admin_client, lat=12.9800, lon=77.6000)

    en_route_list = admin_client.get("/api/emergencies?status=EN_ROUTE").json()
    assert len(en_route_list) == 1
    assert en_route_list[0]["id"] == em1_id
    assert en_route_list[0]["status"] == "EN_ROUTE"

    pending_list = admin_client.get("/api/emergencies?status=PENDING").json()
    assert len(pending_list) == 1
    assert pending_list[0]["id"] == em2_id
    assert pending_list[0]["status"] == "PENDING"

    completed_list = admin_client.get("/api/emergencies?status=COMPLETED").json()
    assert len(completed_list) == 0


def test_invalid_emergency_lifecycle_transitions(admin_client):
    """
    Issue 3 Regression Test:
    Verify direct legacy completion is blocked (409/410), invalid transitions are rejected (400),
    and post-handover terminal state (COMPLETED) cannot transition back to active states.
    """
    em_id = setup_emergency_with_client(admin_client)

    bad_comp = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "COMPLETED"})
    assert bad_comp.status_code == 409

    bad_scene = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "AT_SCENE"})
    assert bad_scene.status_code == 400

    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-01-TRANS-1",
        "latitude": 12.9700,
        "longitude": 77.5900,
        "status": "AVAILABLE"
    }).json()
    hosp = admin_client.post("/api/hospitals", json={
        "name": "Trans Test Hospital",
        "address": "25 Trans Rd",
        "latitude": 12.9800,
        "longitude": 77.6000,
        "contact_information": "108",
        "is_active": True,
    }).json()
    assert admin_client.post("/api/v1/assignments", json={
        "emergency_id": em_id,
        "ambulance_id": amb["id"],
        "hospital_id": hosp["id"],
    }).status_code == 201

    bad_transport = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "TRANSPORTING"})
    assert bad_transport.status_code == 400

    p1 = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "EN_ROUTE"})
    assert p1.status_code == 200

    bad_en_route_comp = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "COMPLETED"})
    assert bad_en_route_comp.status_code == 409

    p2 = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "AT_SCENE"})
    assert p2.status_code == 200

    p3 = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "TRANSPORTING"})
    assert p3.status_code == 200

    bad_back = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "EN_ROUTE"})
    assert bad_back.status_code == 400

    # Complete properly via hospital accept + AT_HOSPITAL + handover
    assert admin_client.post(f"/api/v1/emergencies/{em_id}/hospital-accept", json={"notes": "ER ready"}).status_code == 200
    assert admin_client.patch(f"/api/v1/ambulances/{amb['id']}/status", json={"status": "AT_HOSPITAL"}).status_code == 200
    p4 = admin_client.post(f"/api/v1/emergencies/{em_id}/handover", json={"notes": "Patient received"})
    assert p4.status_code == 200
    assert p4.json()["emergency_status"] == "COMPLETED"

    to_en_route = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "EN_ROUTE"})
    assert to_en_route.status_code == 400
    assert "Invalid emergency status transition from 'COMPLETED'" in to_en_route.json()["detail"]

    to_at_scene = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "AT_SCENE"})
    assert to_at_scene.status_code == 400

    to_cancelled = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "CANCELLED"})
    assert to_cancelled.status_code == 400


def test_cancelled_emergency_cannot_transition(admin_client):
    """
    Issue 3 Regression Test:
    Verify that a CANCELLED emergency cannot return to any active state.
    """
    em_id = setup_emergency_with_client(admin_client)
    cancel_resp = admin_client.post(f"/api/emergencies/{em_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    res1 = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "DISPATCHED"})
    assert res1.status_code == 400
    assert "Invalid emergency status transition from 'CANCELLED'" in res1.json()["detail"]

    res2 = admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "EN_ROUTE"})
    assert res2.status_code == 400

    # Retired legacy /dispatch returns 410 Gone
    disp = admin_client.post(f"/api/emergencies/{em_id}/dispatch")
    assert disp.status_code == 410

