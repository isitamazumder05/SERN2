def test_ambulance_registration_and_retrieval(admin_client):
    """Test registering an ambulance and retrieving it by ID and list."""
    payload = {
        "registration_number": "KA-01-EA-1234",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "status": "AVAILABLE"
    }
    create_resp = admin_client.post("/api/ambulances", json=payload)
    assert create_resp.status_code == 201
    amb_data = create_resp.json()
    assert amb_data["id"] is not None
    assert amb_data["registration_number"] == "KA-01-EA-1234"
    assert amb_data["status"] == "AVAILABLE"

    # Duplicate registration prevention
    dup_resp = admin_client.post("/api/ambulances", json=payload)
    assert dup_resp.status_code == 409

    # Retrieve by ID
    get_resp = admin_client.get(f"/api/ambulances/{amb_data['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["registration_number"] == "KA-01-EA-1234"


def test_ambulance_location_and_availability_updates(admin_client):
    """Test updating ambulance coordinates and availability."""
    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-02-ZZ-9999",
        "latitude": 12.9000,
        "longitude": 77.5000,
        "status": "AVAILABLE"
    }).json()

    # Update location
    loc_resp = admin_client.patch(
        f"/api/ambulances/{amb['id']}/location",
        json={"latitude": 12.9500, "longitude": 77.5500}
    )
    assert loc_resp.status_code == 200
    assert loc_resp.json()["latitude"] == 12.9500
    assert loc_resp.json()["longitude"] == 77.5500

    # Update availability
    avail_resp = admin_client.patch(
        f"/api/ambulances/{amb['id']}/availability",
        json={"status": "UNAVAILABLE"}
    )
    assert avail_resp.status_code == 200
    assert avail_resp.json()["status"] == "UNAVAILABLE"

    # Filter by status
    list_avail = admin_client.get("/api/ambulances?status=AVAILABLE").json()
    assert all(a["status"] == "AVAILABLE" for a in list_avail)


def test_cannot_change_availability_during_active_assignment(admin_client):
    """
    Issue 4 Regression Test:
    Verify that an ambulance with an active assignment cannot be manually marked AVAILABLE or UNAVAILABLE,
    and that completion/cancellation properly restores availability.
    """
    from tests.test_dispatch import setup_emergency_with_client

    em_id = setup_emergency_with_client(admin_client)

    # Register an available ambulance
    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-01-ASSIGN-LOCK",
        "latitude": 12.9720,
        "longitude": 77.5950,
        "status": "AVAILABLE"
    }).json()
    amb_id = amb["id"]

    hosp = admin_client.post("/api/hospitals", json={
        "name": "Assign Lock Hospital",
        "address": "10 Lock Rd",
        "latitude": 12.9760,
        "longitude": 77.6000,
        "contact_information": "108",
        "is_active": True,
    }).json()
    hosp_id = hosp["id"]

    # Legacy auto-dispatch endpoint is retired (410)
    assert admin_client.post(f"/api/emergencies/{em_id}/dispatch").status_code == 410

    # Explicit v1 assignment dispatches ambulance safely
    disp = admin_client.post(
        "/api/v1/assignments",
        json={"emergency_id": em_id, "ambulance_id": amb_id, "hospital_id": hosp_id},
    )
    assert disp.status_code == 201
    assert admin_client.get(f"/api/ambulances/{amb_id}").json()["status"] == "ASSIGNED"

    # 1. Attempt to manually set availability to AVAILABLE while assigned -> 409 Conflict
    patch_avail = admin_client.patch(
        f"/api/ambulances/{amb_id}/availability",
        json={"status": "AVAILABLE"}
    )
    assert patch_avail.status_code == 409
    assert "active assignment" in patch_avail.json()["detail"].lower()

    # 2. Attempt to manually set availability to UNAVAILABLE while assigned -> 409 Conflict
    patch_unavail = admin_client.patch(
        f"/api/ambulances/{amb_id}/availability",
        json={"status": "UNAVAILABLE"}
    )
    assert patch_unavail.status_code == 409
    assert "active assignment" in patch_unavail.json()["detail"].lower()

    # 3. Attempt general PATCH with status change -> 409 Conflict
    patch_general = admin_client.patch(
        f"/api/ambulances/{amb_id}",
        json={"status": "AVAILABLE"}
    )
    assert patch_general.status_code == 409
    assert "active assignment" in patch_general.json()["detail"].lower()

    # Ambulance status must still be ASSIGNED
    assert admin_client.get(f"/api/ambulances/{amb_id}").json()["status"] == "ASSIGNED"

    # 4. Location update during active assignment SHOULD be permitted (telemetry continues)
    loc_update = admin_client.patch(
        f"/api/ambulances/{amb_id}/location",
        json={"latitude": 12.9730, "longitude": 77.5960}
    )
    assert loc_update.status_code == 200
    assert loc_update.json()["latitude"] == 12.9730

    # 5. Legacy direct completion is retired (410); complete via explicit hospital accept + handover
    assert admin_client.post(f"/api/emergencies/{em_id}/complete").status_code == 410
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "EN_ROUTE"}).status_code == 200
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "AT_SCENE"}).status_code == 200
    assert admin_client.patch(f"/api/emergencies/{em_id}/status", json={"status": "TRANSPORTING"}).status_code == 200
    assert admin_client.post(f"/api/v1/emergencies/{em_id}/hospital-accept", json={"notes": "ER ready"}).status_code == 200
    assert admin_client.patch(f"/api/v1/ambulances/{amb_id}/status", json={"status": "AT_HOSPITAL"}).status_code == 200
    comp = admin_client.post(f"/api/v1/emergencies/{em_id}/handover", json={"notes": "Patient transferred"})
    assert comp.status_code == 200

    # Verify ambulance is now AVAILABLE
    freed_amb = admin_client.get(f"/api/ambulances/{amb_id}").json()
    assert freed_amb["status"] == "AVAILABLE"

    # 6. Now that the ambulance is unassigned, manual availability change IS permitted
    unavail_resp = admin_client.patch(
        f"/api/ambulances/{amb_id}/availability",
        json={"status": "UNAVAILABLE"}
    )
    assert unavail_resp.status_code == 200
    assert unavail_resp.json()["status"] == "UNAVAILABLE"

    avail_resp = admin_client.patch(
        f"/api/ambulances/{amb_id}/availability",
        json={"status": "AVAILABLE"}
    )
    assert avail_resp.status_code == 200
    assert avail_resp.json()["status"] == "AVAILABLE"


def test_ambulance_telemetry_streaming(admin_client):
    """
    Test real-time GPS telemetry ingestion endpoint.
    Unassigned units cannot spoof active transit stages (409); active mission units update telemetry cleanly.
    """
    from tests.test_dispatch import setup_emergency_with_client

    em_id = setup_emergency_with_client(admin_client)
    amb = admin_client.post("/api/ambulances", json={
        "registration_number": "KA-04-TELEMETRY",
        "latitude": 12.9100,
        "longitude": 77.5800,
        "status": "AVAILABLE"
    }).json()
    amb_id = amb["id"]

    telem_payload = {
        "latitude": 12.9250,
        "longitude": 77.5950,
        "speed_kmh": 62.5,
        "heading_deg": 145.0,
        "distance_remaining_km": 2.4,
        "eta_seconds": 138,
        "status": "EN_ROUTE"
    }

    # Unassigned ambulance cannot jump to EN_ROUTE via telemetry
    spoof_resp = admin_client.post(f"/api/ambulances/{amb_id}/telemetry", json=telem_payload)
    assert spoof_resp.status_code == 409

    # Assign unit to emergency first, then stream live telemetry
    assign_resp = admin_client.post(
        "/api/v1/assignments",
        json={"emergency_id": em_id, "ambulance_id": amb_id},
    )
    assert assign_resp.status_code == 201

    resp = admin_client.post(f"/api/ambulances/{amb_id}/telemetry", json=telem_payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["latitude"] == 12.9250
    assert data["longitude"] == 77.5950
    assert data["status"] == "EN_ROUTE"


def test_websocket_stream_connection(admin_client, admin_headers):
    """
    Test live WebSocket push connection using single-use short-lived tickets
    and non-browser Bearer header authentication (retired ?token= rejected).
    """
    ticket_resp = admin_client.post("/api/ws/ticket", headers=admin_headers)
    assert ticket_resp.status_code == 201
    ticket = ticket_resp.json()["ticket"]

    with admin_client.websocket_connect(f"/api/ws?ticket={ticket}") as websocket:
        initial = websocket.receive_json()
        assert initial["type"] == "CONNECTION_ESTABLISHED"
        websocket.send_text("ping")
        pong = websocket.receive_json()
        assert pong["type"] == "pong"

    # Non-browser Bearer header auth continues to work cleanly
    with admin_client.websocket_connect("/api/ws", headers=admin_headers) as websocket:
        initial = websocket.receive_json()
        assert initial["type"] == "CONNECTION_ESTABLISHED"

