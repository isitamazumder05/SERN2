import io
from unittest.mock import patch

import pytest
from PIL import Image

from app.models.ambulance import Ambulance
from app.models.assignment import Assignment
from app.models.audit_log import AuditLog
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident
from app.models.notification import Notification
from app.models.user import User
from app.routes.auth import create_access_token
from app.services.ml_service import MLServiceError, ml_service
from app.services.websocket_manager import ws_manager
from app.utils.passwords import hash_password


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (16, 16), color=(220, 40, 40))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _create_m9_ecosystem(db_session):
    citizen = User(
        name="M9 Test Citizen",
        email="citizen@m9.test",
        password_hash=hash_password("CitizenM9!2026"),
        role="Public Citizen",
        is_active=True,
        token_version=0,
    )
    other_citizen = User(
        name="M9 Other Citizen",
        email="other.citizen@m9.test",
        password_hash=hash_password("CitizenM9!2026"),
        role="Public Citizen",
        is_active=True,
        token_version=0,
    )
    admin = User(
        name="M9 Test Admin",
        email="admin@m9.test",
        password_hash=hash_password("AdminM9!2026"),
        role="Administrator",
        credential_id="ADMIN-M9-01",
        is_active=True,
        token_version=0,
    )
    hosp_1 = Hospital(
        hospital_code="HOSP-M9-01",
        name="M9 Primary Trauma Center",
        address="100 Outer Ring Rd, Bengaluru",
        latitude=12.9355,
        longitude=77.5175,
        contact_information="+91-80-90001001",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
        facilities=["EMERGENCY", "TRAUMA", "ICU"],
        general_beds_total=20,
        general_beds_available=5,
        icu_beds_total=8,
        icu_beds_available=3,
        trauma_capacity_total=4,
        trauma_capacity_available=2,
    )
    hosp_2 = Hospital(
        hospital_code="HOSP-M9-02",
        name="M9 Secondary Medical Center",
        address="200 Bannerghatta Rd, Bengaluru",
        latitude=12.8948,
        longitude=77.5976,
        contact_information="+91-80-90001002",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
        facilities=["EMERGENCY", "TRAUMA", "ICU"],
        general_beds_total=15,
        general_beds_available=4,
        icu_beds_total=6,
        icu_beds_available=2,
        trauma_capacity_total=3,
        trauma_capacity_available=1,
    )
    amb = Ambulance(
        registration_number="KA-01-M9-0001",
        ambulance_code="AMB-M9-01",
        vehicle_type="ALS",
        latitude=12.9250,
        longitude=77.5938,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    db_session.add_all([citizen, other_citizen, admin, hosp_1, hosp_2, amb])
    db_session.flush()

    amb_staff = User(
        name="M9 Medic One",
        email="medic@m9.test",
        password_hash=hash_password("MedicM9!2026"),
        role="Ambulance Staff",
        credential_id=amb.registration_number,
        ambulance_id=amb.id,
        is_active=True,
        token_version=0,
    )
    hosp_1_staff = User(
        name="M9 Hospital 1 Desk",
        email="hosp1@m9.test",
        password_hash=hash_password("Hosp1M9!2026"),
        role="Hospital Staff",
        credential_id=hosp_1.hospital_code,
        hospital_id=hosp_1.id,
        is_active=True,
        token_version=0,
    )
    hosp_2_staff = User(
        name="M9 Hospital 2 Desk",
        email="hosp2@m9.test",
        password_hash=hash_password("Hosp2M9!2026"),
        role="Hospital Staff",
        credential_id=hosp_2.hospital_code,
        hospital_id=hosp_2.id,
        is_active=True,
        token_version=0,
    )
    db_session.add_all([amb_staff, hosp_1_staff, hosp_2_staff])
    db_session.flush()
    amb.assigned_staff_user_id = amb_staff.id
    hosp_1.registered_by_user_id = hosp_1_staff.id
    hosp_2.registered_by_user_id = hosp_2_staff.id
    db_session.commit()

    def _hdr(u):
        tok = create_access_token(
            {
                "sub": str(u.id),
                "email": u.email,
                "role": u.role,
                "name": u.name,
                "credential_id": u.credential_id,
                "ambulance_id": u.ambulance_id,
                "hospital_id": u.hospital_id,
                "tv": u.token_version or 0,
            }
        )
        return {"Authorization": f"Bearer {tok}"}

    return {
        "citizen": citizen,
        "other_citizen": other_citizen,
        "admin": admin,
        "amb": amb,
        "amb_staff": amb_staff,
        "hosp_1": hosp_1,
        "hosp_1_staff": hosp_1_staff,
        "hosp_2": hosp_2,
        "hosp_2_staff": hosp_2_staff,
        "h_citizen": _hdr(citizen),
        "h_other_citizen": _hdr(other_citizen),
        "h_admin": _hdr(admin),
        "h_amb": _hdr(amb_staff),
        "h_hosp1": _hdr(hosp_1_staff),
        "h_hosp2": _hdr(hosp_2_staff),
    }


def test_m9_full_end_to_end_lifecycle_cross_role_and_ws_consistency(client, db_session):
    eco = _create_m9_ecosystem(db_session)

    # Phase 2: Citizen submits invalid GPS -> rejected 422
    bad_gps = client.post(
        "/api/v1/incidents",
        json={
            "category": "ROAD_CRASH",
            "severity": "HIGH",
            "description": "Invalid coordinate test",
            "latitude": 120.0,
            "longitude": 77.59,
        },
        headers=eco["h_citizen"],
    )
    assert bad_gps.status_code == 422

    # Phase 2: Citizen submits valid incident with PNG evidence
    submit_res = client.post(
        "/api/v1/incidents",
        data={
            "category": "ROAD_CRASH",
            "severity": "HIGH",
            "description": "Two-car collision near Silk Board junction",
            "latitude": "12.9177",
            "longitude": "77.6238",
            "address_label": "Silk Board Junction, Bengaluru",
        },
        files=[("files", ("crash.png", _make_png_bytes(), "image/png"))],
        headers=eco["h_citizen"],
    )
    assert submit_res.status_code == 201, submit_res.text
    inc = submit_res.json()
    inc_id = inc["id"]
    assert inc["status"] == "PENDING_VERIFICATION"
    assert len(inc["media"]) == 1

    # Cross-role isolation: other citizen cannot view or update this private incident
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=eco["h_other_citizen"]).status_code == 403
    assert client.post(
        f"/api/v1/incidents/{inc_id}/verify",
        json={"action": "APPROVE_DISPATCH"},
        headers=eco["h_citizen"],
    ).status_code == 403

    # Admin requests more info -> Citizen provides more info -> Admin verifies -> Admin approves dispatch
    req_info = client.post(
        f"/api/v1/incidents/{inc_id}/request-info",
        json={"prompt": "Confirm number of injured passengers"},
        headers=eco["h_admin"],
    )
    assert req_info.status_code == 200, req_info.text
    assert req_info.json()["status"] == "MORE_INFO_REQUESTED"

    more_info = client.post(
        f"/api/v1/incidents/{inc_id}/more-info",
        json={"response_text": "Two passengers conscious, one injured"},
        headers=eco["h_citizen"],
    )
    assert more_info.status_code == 200, more_info.text
    assert more_info.json()["status"] == "PENDING_VERIFICATION"

    verify_res = client.post(
        f"/api/v1/incidents/{inc_id}/verify",
        json={"reason": "Verified via citizen report and photo"},
        headers=eco["h_admin"],
    )
    assert verify_res.status_code == 200, verify_res.text
    assert verify_res.json()["status"] == "VERIFIED"

    approve_disp_res = client.post(
        f"/api/v1/incidents/{inc_id}/approve-dispatch",
        json={"notes": "Authorized for ambulance dispatch"},
        headers=eco["h_admin"],
    )
    assert approve_disp_res.status_code == 200, approve_disp_res.text
    verified = approve_disp_res.json()
    assert verified["status"] == "DISPATCH_APPROVED"
    emergency_id = verified["emergency_id"]
    assert emergency_id is not None

    # Phase 3 & 7: Read-only dispatch simulation does NOT mutate DB or create assignment
    sim_res = client.post(
        "/api/v1/dispatch/simulate",
        json={"incident_id": inc_id, "optimization": "FASTEST"},
        headers=eco["h_admin"],
    )
    assert sim_res.status_code == 200, sim_res.text
    sim_body = sim_res.json()
    assert sim_body["simulated"] is True
    assert sim_body["non_mutating"] is True
    assert db_session.query(Assignment).count() == 0

    # Non-admin cannot execute real dispatch
    assert (
        client.post(
            "/api/v1/dispatch/approve",
            json={
                "incident_id": inc_id,
                "ambulance_id": eco["amb"].id,
                "hospital_id": eco["hosp_1"].id,
                "optimization": "FASTEST",
            },
            headers=eco["h_amb"],
        ).status_code
        == 403
    )

    # Admin executes atomic dispatch approval
    dispatch_res = client.post(
        "/api/v1/dispatch/approve",
        json={
            "incident_id": inc_id,
            "ambulance_id": eco["amb"].id,
            "hospital_id": eco["hosp_1"].id,
            "optimization": "FASTEST",
            "notes": "Dispatched nearest ALS unit",
        },
        headers=eco["h_admin"],
    )
    assert dispatch_res.status_code == 201, dispatch_res.text
    assert db_session.query(Assignment).filter(Assignment.status == "ACTIVE").count() == 1

    # Duplicate dispatch for same incident fails cleanly (409)
    dup_dispatch = client.post(
        "/api/v1/dispatch/approve",
        json={
            "incident_id": inc_id,
            "ambulance_id": eco["amb"].id,
            "hospital_id": eco["hosp_1"].id,
        },
        headers=eco["h_admin"],
    )
    assert dup_dispatch.status_code == 409

    # Phase 4: Hospital 2 cannot accept/reject a patient routed to Hospital 1
    assert (
        client.post(
            f"/api/v1/emergencies/{emergency_id}/hospital-accept",
            json={"notes": "Wrong hospital"},
            headers=eco["h_hosp2"],
        ).status_code
        == 403
    )

    # Hospital 1 accepts incoming patient
    accept_res = client.post(
        f"/api/v1/emergencies/{emergency_id}/hospital-accept",
        json={"notes": "Trauma bay 1 ready"},
        headers=eco["h_hosp1"],
    )
    assert accept_res.status_code == 200, accept_res.text
    assert accept_res.json()["hospital_acceptance_status"] == "ACCEPTED"

    # Ambulance progresses through mission statuses; invalid skip fails
    assert (
        client.patch(
            f"/api/v1/ambulances/{eco['amb'].id}/status",
            json={"status": "AT_HOSPITAL"},
            headers=eco["h_amb"],
        ).status_code
        == 409
    )

    # Handover before AT_HOSPITAL is blocked (409)
    assert (
        client.post(
            f"/api/v1/emergencies/{emergency_id}/handover",
            json={"notes": "Premature handover"},
            headers=eco["h_hosp1"],
        ).status_code
        == 409
    )

    for next_status in ("EN_ROUTE", "AT_SCENE", "TRANSPORTING", "AT_HOSPITAL"):
        st_res = client.patch(
            f"/api/v1/ambulances/{eco['amb'].id}/status",
            json={"status": next_status},
            headers=eco["h_amb"],
        )
        assert st_res.status_code == 200, f"Failed {next_status}: {st_res.text}"

    # Hospital 1 confirms handover -> emergency COMPLETED, incident RESOLVED, ambulance AVAILABLE
    handover_res = client.post(
        f"/api/v1/emergencies/{emergency_id}/handover",
        json={"notes": "Patient transferred to trauma team"},
        headers=eco["h_hosp1"],
    )
    assert handover_res.status_code == 200, handover_res.text

    db_session.expire_all()
    final_inc = db_session.query(Incident).filter(Incident.id == inc_id).first()
    final_em = db_session.query(Emergency).filter(Emergency.id == emergency_id).first()
    final_amb = db_session.query(Ambulance).filter(Ambulance.id == eco["amb"].id).first()
    assert final_inc.status == "RESOLVED"
    assert final_em.status == "COMPLETED"
    assert final_em.hospital_acceptance_status == "HANDED_OVER"
    assert final_amb.status == "AVAILABLE"
    assert db_session.query(Assignment).filter(Assignment.status == "ACTIVE").count() == 0

    # Hospital capacity bounds check: negative / exceeding total rejected
    bad_cap = client.patch(
        f"/api/v1/hospitals/{eco['hosp_1'].id}/capacity",
        json={
            "general_beds_total": 20,
            "general_beds_available": 25,
            "icu_beds_total": 8,
            "icu_beds_available": -1,
            "trauma_capacity_total": 4,
            "trauma_capacity_available": 2,
            "availability_status": "OPEN",
        },
        headers=eco["h_hosp1"],
    )
    assert bad_cap.status_code in (400, 422)

    # Cross-hospital capacity isolation: Hosp 2 cannot edit Hosp 1 capacity
    assert (
        client.patch(
            f"/api/v1/hospitals/{eco['hosp_1'].id}/capacity",
            json={
                "general_beds_total": 20,
                "general_beds_available": 10,
                "icu_beds_total": 8,
                "icu_beds_available": 4,
                "trauma_capacity_total": 4,
                "trauma_capacity_available": 2,
                "availability_status": "OPEN",
            },
            headers=eco["h_hosp2"],
        ).status_code
        == 403
    )

    # Phase 6: WebSocket single-use ticket & ?token= retirement
    ticket_res = client.post("/api/ws/ticket", headers=eco["h_hosp1"])
    assert ticket_res.status_code == 201
    ticket = ticket_res.json()["ticket"]

    with client.websocket_connect(f"/api/ws?ticket={ticket}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "CONNECTION_ESTABLISHED"

    # Reusing the same single-use ticket is rejected
    with pytest.raises(Exception):
        with client.websocket_connect(f"/api/ws?ticket={ticket}") as ws:
            ws.receive_json()

    # Legacy ?token= query string is rejected
    with pytest.raises(Exception):
        with client.websocket_connect("/api/ws?token=legacy-jwt") as ws:
            ws.receive_json()

    # Notification PII redaction & AuditLog immutability
    notes = db_session.query(Notification).all()
    assert len(notes) > 0
    for n in notes:
        assert "CitizenM9!" not in (n.message or "")

    audit_entry = db_session.query(AuditLog).first()
    assert audit_entry is not None
    with pytest.raises(Exception):
        audit_entry.action = "TAMPERED"
        db_session.commit()
    db_session.rollback()


def test_m9_ml_failure_does_not_block_citizen_incident_reporting(client, db_session):
    eco = _create_m9_ecosystem(db_session)

    with patch.object(ml_service, "predict", side_effect=MLServiceError("Simulated model offline")):
        # ML advisory endpoint returns controlled error, but citizen incident submission still succeeds
        res = client.post(
            "/api/v1/incidents",
            json={
                "category": "ROAD_CRASH",
                "severity": "MODERATE",
                "description": "Reporting works even when ML is offline",
                "latitude": 12.9716,
                "longitude": 77.5946,
            },
            headers=eco["h_citizen"],
        )
        assert res.status_code == 201, res.text
        assert res.json()["status"] == "PENDING_VERIFICATION"


def test_m9_ws_authorization_filtering_blocks_cross_resource_events(db_session):
    eco = _create_m9_ecosystem(db_session)

    ok_h1, hosp1_principal = ws_manager._resolve_connection_principal(
        db_session,
        {
            "role": "Hospital Staff",
            "sub": str(eco["hosp_1_staff"].id),
            "hospital_id": eco["hosp_1"].id,
            "tv": eco["hosp_1_staff"].token_version,
        },
    )
    ok_amb, amb1_principal = ws_manager._resolve_connection_principal(
        db_session,
        {
            "role": "Ambulance Staff",
            "sub": str(eco["amb_staff"].id),
            "ambulance_id": eco["amb"].id,
            "tv": eco["amb_staff"].token_version,
        },
    )
    ok_cit, citizen_principal = ws_manager._resolve_connection_principal(
        db_session,
        {
            "role": "Public Citizen",
            "sub": str(eco["citizen"].id),
            "tv": eco["citizen"].token_version,
        },
    )
    assert ok_h1 and ok_amb and ok_cit

    # Hospital 1 cannot receive Hospital 2 incident/dispatch events
    ev_h2_ctx = ws_manager._resolve_event_context(
        db_session, "INCIDENT_DISPATCH_APPROVED", {"hospital_id": eco["hosp_2"].id}, None
    )
    assert not ws_manager._is_authorized(db_session, hosp1_principal, "INCIDENT_DISPATCH_APPROVED", ev_h2_ctx)

    ev_h1_ctx = ws_manager._resolve_event_context(
        db_session, "INCIDENT_DISPATCH_APPROVED", {"hospital_id": eco["hosp_1"].id}, None
    )
    assert ws_manager._is_authorized(db_session, hosp1_principal, "INCIDENT_DISPATCH_APPROVED", ev_h1_ctx)

    # Ambulance 1 cannot receive Ambulance 2 dispatch/status events
    ev_a2_ctx = ws_manager._resolve_event_context(
        db_session, "AMBULANCE_STATUS_UPDATED", {"ambulance_id": eco["amb"].id + 99}, None
    )
    assert not ws_manager._is_authorized(db_session, amb1_principal, "AMBULANCE_STATUS_UPDATED", ev_a2_ctx)

    ev_a1_ctx = ws_manager._resolve_event_context(
        db_session, "AMBULANCE_STATUS_UPDATED", {"ambulance_id": eco["amb"].id}, None
    )
    assert ws_manager._is_authorized(db_session, amb1_principal, "AMBULANCE_STATUS_UPDATED", ev_a1_ctx)

    # Citizen cannot receive another citizen's incident update
    ev_c2_ctx = ws_manager._resolve_event_context(
        db_session, "INCIDENT_UPDATED", {"reporter_user_id": eco["other_citizen"].id}, None
    )
    assert not ws_manager._is_authorized(db_session, citizen_principal, "INCIDENT_UPDATED", ev_c2_ctx)

    ev_c1_ctx = ws_manager._resolve_event_context(
        db_session, "INCIDENT_UPDATED", {"reporter_user_id": eco["citizen"].id}, None
    )
    assert ws_manager._is_authorized(db_session, citizen_principal, "INCIDENT_UPDATED", ev_c1_ctx)


def test_m14_websocket_ticket_redacted_from_backend_and_nginx_logs(client, db_session, caplog):
    import logging
    from pathlib import Path
    from app.utils.log_redaction import SensitiveQueryParamFilter, redact_sensitive_query_params

    # 1. Unit check on Uvicorn-style access LogRecord (args[2] holds full_path with query string)
    flt = SensitiveQueryParamFilter()
    rec = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:51234", "GET", "/api/ws?ticket=raw-secret-ws-ticket-999", "1.1", 101),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    formatted = rec.getMessage()
    assert "raw-secret-ws-ticket-999" not in formatted
    assert "/api/ws?ticket=[REDACTED]" in formatted
    assert "101" in formatted

    # Preserves non-sensitive query params while redacting ticket/token
    assert (
        redact_sensitive_query_params("/api/v1/incidents?status=VERIFIED&ticket=abc123&limit=10")
        == "/api/v1/incidents?status=VERIFIED&ticket=[REDACTED]&limit=10"
    )

    # 2. Live WS ticket + connect never exposes raw ticket in backend logs
    eco = _create_m9_ecosystem(db_session)
    ticket_res = client.post("/api/ws/ticket", headers=eco["h_hosp1"])
    assert ticket_res.status_code == 201
    raw_ticket = ticket_res.json()["ticket"]

    with caplog.at_level(logging.DEBUG):
        with client.websocket_connect(f"/api/ws?ticket={raw_ticket}") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "CONNECTION_ESTABLISHED"

    for record in caplog.records:
        assert raw_ticket not in record.getMessage()

    # 3. Nginx config uses redacted log format
    nginx_conf = (Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "map $request_uri $redacted_request_uri" in nginx_conf
    assert "log_format sern_redacted" in nginx_conf
    assert "access_log /var/log/nginx/access.log sern_redacted;" in nginx_conf
