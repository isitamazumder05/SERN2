import io
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import settings
from app.models.accident import Accident
from app.models.ambulance import Ambulance
from app.models.emergency import Emergency
from app.models.hospital import Hospital
from app.models.incident import Incident
from app.models.user import User
from app.routes.auth import hash_password
from app.services.ml_service import MLService
from app.services.upload_service import UploadService, UploadValidationError
from tests.conftest import MockPredictor, make_auth_headers


def _make_image_bytes(fmt: str = "PNG", size=(24, 24), color=(180, 40, 40)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color)
    img.save(buf, format=fmt)
    return buf.getvalue()


def _create_citizen_and_headers(db_session: Session, label: str = "c1"):
    email = f"{label}_{uuid.uuid4().hex[:8]}@citizen.sern.local"
    user = User(
        name=f"Citizen {label.upper()}",
        email=email,
        password_hash=hash_password("CitizenPass!2026"),
        role="Public Citizen",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    headers = make_auth_headers(role="Public Citizen", sub=str(user.id), email=user.email, name=user.name)
    return user, headers


def _create_admin_headers(db_session: Session):
    admin = User(
        name="Ops Commander",
        email=f"admin_{uuid.uuid4().hex[:8]}@sern.local",
        password_hash=hash_password("AdminPass!2026"),
        role="Administrator",
        credential_id="ADMIN-HQ-2026",
        is_active=True,
    )
    db_session.add(admin)
    db_session.commit()
    db_session.refresh(admin)
    headers = make_auth_headers(
        role="Administrator",
        sub=str(admin.id),
        email=admin.email,
        name=admin.name,
        credential_id="ADMIN-HQ-2026",
    )
    return admin, headers


def test_complete_citizen_incident_lifecycle_with_more_info_and_separate_dispatch_approval(
    client: TestClient, db_session: Session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    _, c1_headers = _create_citizen_and_headers(db_session, "alice")
    _, admin_hdrs = _create_admin_headers(db_session)

    # 1. Citizen submits incident with GPS coordinates and PNG image via multipart/form-data
    png_bytes = _make_image_bytes("PNG")
    report_resp = client.post(
        "/api/v1/incidents",
        headers=c1_headers,
        data={
            "category": "road_crash",
            "severity": "high",
            "description": "Two-car collision near Silk Board junction blocking left lane.",
            "latitude": "12.9177",
            "longitude": "77.6238",
            "address_label": "Silk Board Junction, Bengaluru",
        },
        files=[("files", ("crash_scene.png", png_bytes, "image/png"))],
    )
    assert report_resp.status_code == 201
    inc = report_resp.json()
    inc_id = inc["id"]
    assert inc["status"] == "PENDING_VERIFICATION"
    assert inc["source"] == "CITIZEN_REPORT"
    assert inc["category"] == "ROAD_CRASH"
    assert inc["severity"] == "HIGH"
    assert inc["emergency_id"] is None
    assert inc["ml_advisory"] is None
    assert len(inc["media"]) == 1
    assert [ev["to_status"] for ev in inc["events"]] == ["REPORTED", "PENDING_VERIFICATION"]

    # Supporting evidence image can be downloaded by reporter and admin
    media_url = inc["media"][0]["download_url"]
    dl_resp = client.get(media_url, headers=c1_headers)
    assert dl_resp.status_code == 200
    assert dl_resp.content == png_bytes
    assert dl_resp.headers.get("x-content-type-options") == "nosniff"

    # 2. Admin reviews queue with filters and requests more information
    queue_resp = client.get(
        "/api/v1/incidents?status=PENDING_VERIFICATION&category=ROAD_CRASH&search=Silk",
        headers=admin_hdrs,
    )
    assert queue_resp.status_code == 200
    assert queue_resp.json()["total"] == 1

    # Cannot approve dispatch before verification
    assert (
        client.post(f"/api/v1/incidents/{inc_id}/approve-dispatch", json={}, headers=admin_hdrs).status_code
        == 409
    )

    req_info = client.post(
        f"/api/v1/incidents/{inc_id}/request-info",
        json={"prompt": "Please confirm if anyone is trapped inside either vehicle."},
        headers=admin_hdrs,
    )
    assert req_info.status_code == 200
    assert req_info.json()["status"] == "MORE_INFO_REQUESTED"
    assert "trapped" in req_info.json()["more_info_prompt"]

    # 3. Citizen responds to MORE_INFO_REQUESTED with text + additional JPEG photo
    jpg_bytes = _make_image_bytes("JPEG")
    more_info_resp = client.post(
        f"/api/v1/incidents/{inc_id}/more-info",
        headers=c1_headers,
        data={
            "response_text": "One passenger has leg trauma; ambulance access clear from south.",
            "severity": "CRITICAL",
        },
        files=[("files", ("followup.jpg", jpg_bytes, "image/jpeg"))],
    )
    assert more_info_resp.status_code == 200
    updated_inc = more_info_resp.json()
    assert updated_inc["status"] == "PENDING_VERIFICATION"
    assert updated_inc["severity"] == "CRITICAL"
    assert "leg trauma" in updated_inc["reporter_follow_up"]
    assert len(updated_inc["media"]) == 2

    # 4. Admin verifies incident -> MUST NOT auto-approve dispatch or create an Emergency
    verify_resp = client.post(
        f"/api/v1/incidents/{inc_id}/verify",
        json={"reason": "Corroborated by reporter photo and traffic CCTV check."},
        headers=admin_hdrs,
    )
    assert verify_resp.status_code == 200
    verified_inc = verify_resp.json()
    assert verified_inc["status"] == "VERIFIED"
    assert verified_inc["verified_at"] is not None
    assert verified_inc["emergency_id"] is None
    assert verified_inc["dispatch_approved_at"] is None
    assert db_session.query(Emergency).count() == 0

    # 5. Admin separately approves dispatch -> creates Emergency(PENDING, accident_id=None)
    approve_resp = client.post(
        f"/api/v1/incidents/{inc_id}/approve-dispatch",
        json={"reason": "Critical trauma verified; authorize emergency dispatch."},
        headers=admin_hdrs,
    )
    assert approve_resp.status_code == 200
    approved_inc = approve_resp.json()
    assert approved_inc["status"] == "DISPATCH_APPROVED"
    assert approved_inc["emergency_id"] is not None
    assert approved_inc["emergency_status"] == "PENDING"
    assert approved_inc["dispatch_approved_at"] is not None

    # Duplicate dispatch approval blocked (409)
    assert (
        client.post(f"/api/v1/incidents/{inc_id}/approve-dispatch", json={}, headers=admin_hdrs).status_code
        == 409
    )

    # 6. Audit log recorded all lifecycle actions
    audits = client.get(f"/api/v1/audits?incident_id={inc_id}", headers=admin_hdrs).json()
    actions = {item["action"] for item in audits["items"]}
    assert {
        "INCIDENT_REPORTED",
        "INCIDENT_MORE_INFO_REQUESTED",
        "INCIDENT_MORE_INFO_SUBMITTED",
        "INCIDENT_VERIFIED",
        "INCIDENT_DISPATCH_APPROVED",
    }.issubset(actions)


def test_incident_rejection_requires_reason_and_blocks_further_transitions(
    client: TestClient, db_session: Session
):
    _, c_hdrs = _create_citizen_and_headers(db_session, "bob")
    _, admin_hdrs = _create_admin_headers(db_session)

    create_resp = client.post(
        "/api/v1/incidents",
        headers=c_hdrs,
        json={
            "category": "OTHER",
            "severity": "LOW",
            "description": "Minor bumper tap reported on outer ring road.",
            "latitude": 12.95,
            "longitude": 77.65,
        },
    )
    assert create_resp.status_code == 201
    inc_id = create_resp.json()["id"]

    # Reject without reason or blank reason rejected (422)
    assert client.post(f"/api/v1/incidents/{inc_id}/reject", json={"reason": "  "}, headers=admin_hdrs).status_code == 422
    assert client.post(f"/api/v1/incidents/{inc_id}/reject", json={}, headers=admin_hdrs).status_code == 422
    assert client.post(f"/api/v1/incidents/{inc_id}/request-info", json={"prompt": " "}, headers=admin_hdrs).status_code == 422

    rej_resp = client.post(
        f"/api/v1/incidents/{inc_id}/reject",
        json={"reason": "Duplicate false alarm confirmed on junction camera."},
        headers=admin_hdrs,
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["status"] == "REJECTED"
    assert rej_resp.json()["resolved_at"] is not None
    assert "false alarm" in rej_resp.json()["verification_reason"]

    # Rejected incident cannot be verified, requested for info, or dispatch-approved
    assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={}, headers=admin_hdrs).status_code == 409
    assert client.post(f"/api/v1/incidents/{inc_id}/request-info", json={"prompt": "Any injuries?"}, headers=admin_hdrs).status_code == 409
    assert client.post(f"/api/v1/incidents/{inc_id}/approve-dispatch", json={}, headers=admin_hdrs).status_code == 409
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/more-info",
            json={"response_text": "Additional detail"},
            headers=c_hdrs,
        ).status_code
        == 409
    )


def test_upload_security_validation_and_path_traversal_defense(
    client: TestClient, db_session: Session, tmp_path, monkeypatch
):
    upload_dir = tmp_path / "uploads"
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 50_000)

    _, c_hdrs = _create_citizen_and_headers(db_session, "uploader")
    inc = client.post(
        "/api/v1/incidents",
        headers=c_hdrs,
        json={
            "category": "MEDICAL_EMERGENCY",
            "severity": "MODERATE",
            "description": "Cyclist injured on Indiranagar 100ft road.",
            "latitude": 12.978,
            "longitude": 77.640,
        },
    ).json()
    inc_id = inc["id"]

    # 1. Spoofed MIME/extension containing HTML/script payload
    spoof = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        headers=c_hdrs,
        files=[("files", ("payload.jpg", b"<script>alert('xss')</script>", "image/jpeg"))],
    )
    assert spoof.status_code == 400

    # 2. Disallowed extension (.svg / .php)
    disallowed = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        headers=c_hdrs,
        files=[("files", ("vector.svg", b"<svg></svg>", "image/svg+xml"))],
    )
    assert disallowed.status_code == 400

    # 3. Magic-byte vs extension mismatch (PNG content masquerading as .jpg / image/jpeg)
    mismatch = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        headers=c_hdrs,
        files=[("files", ("photo.jpg", _make_image_bytes("PNG"), "image/jpeg"))],
    )
    assert mismatch.status_code == 400

    # 4. Empty payload rejected
    empty_up = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        headers=c_hdrs,
        files=[("files", ("empty.png", b"", "image/png"))],
    )
    assert empty_up.status_code == 400

    # 5. Oversized payload rejected with 413
    too_big = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        headers=c_hdrs,
        files=[("files", ("large.png", b"\x89PNG\r\n\x1a\n" + (b"A" * 51_000), "image/png"))],
    )
    assert too_big.status_code == 413

    # 6. Path traversal filename is stripped & stored safely inside upload_dir/incidents/<id>/
    webp_bytes = _make_image_bytes("WEBP")
    trav = client.post(
        f"/api/v1/incidents/{inc_id}/media",
        headers=c_hdrs,
        files=[("files", ("../../outside/evil.webp", webp_bytes, "image/webp"))],
    )
    assert trav.status_code == 201
    assert not (tmp_path / "outside").exists()
    assert trav.json()["media"][0]["filename"] == "evil.webp"

    # 7. Direct path traversal check in UploadService
    with pytest.raises(UploadValidationError):
        UploadService.resolve_safe_media_path("../../etc/passwd")


def test_incident_role_and_resource_authorization_isolation(
    client: TestClient, db_session: Session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    _, c1_hdrs = _create_citizen_and_headers(db_session, "owner")
    _, c2_hdrs = _create_citizen_and_headers(db_session, "intruder")
    _, admin_hdrs = _create_admin_headers(db_session)

    # Create incident owned by c1
    png_bytes = _make_image_bytes("PNG")
    c1_inc = client.post(
        "/api/v1/incidents",
        headers=c1_hdrs,
        data={
            "category": "FIRE_TRAUMA",
            "severity": "HIGH",
            "description": "Vehicle smoke near Hebbal flyover.",
            "latitude": 13.035,
            "longitude": 77.597,
        },
        files=[("files", ("evidence.png", png_bytes, "image/png"))],
    ).json()
    inc_id = c1_inc["id"]
    media_url = c1_inc["media"][0]["download_url"]

    # Unauthenticated fails 401
    assert client.get("/api/v1/incidents").status_code == 401
    assert client.post("/api/v1/incidents", json={}).status_code == 401
    assert client.get(media_url).status_code == 401

    # Citizen 2 cannot see c1's report in list, detail, media download, upload, or more-info
    assert client.get("/api/v1/incidents", headers=c2_hdrs).json()["total"] == 0
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=c2_hdrs).status_code == 403
    assert client.get(media_url, headers=c2_hdrs).status_code == 403
    assert (
        client.post(
            f"/api/v1/incidents/{inc_id}/media",
            headers=c2_hdrs,
            files=[("files", ("x.png", png_bytes, "image/png"))],
        ).status_code
        == 403
    )

    # Citizens cannot perform Admin verification actions
    for ep, body in (
        ("verify", {}),
        ("reject", {"reason": "Attempted override"}),
        ("request-info", {"prompt": "Attempted prompt"}),
        ("approve-dispatch", {}),
    ):
        assert client.post(f"/api/v1/incidents/{inc_id}/{ep}", json=body, headers=c1_hdrs).status_code == 403

    # Staff roles cannot masquerade as citizens on citizen submission
    amb1 = Ambulance(registration_number="KA-M2-1", ambulance_code="AMB-M2-1", latitude=12.97, longitude=77.60, status="AVAILABLE", approval_status="APPROVED")
    amb2 = Ambulance(registration_number="KA-M2-2", ambulance_code="AMB-M2-2", latitude=12.98, longitude=77.61, status="AVAILABLE", approval_status="APPROVED")
    hosp1 = Hospital(hospital_code="HOSP-M2-1", name="Hosp 1", address="A1", latitude=12.97, longitude=77.60, contact_information="101", is_active=True, approval_status="APPROVED")
    hosp2 = Hospital(hospital_code="HOSP-M2-2", name="Hosp 2", address="A2", latitude=12.98, longitude=77.61, contact_information="102", is_active=True, approval_status="APPROVED")
    db_session.add_all([amb1, amb2, hosp1, hosp2])
    db_session.commit()

    amb1_hdrs = make_auth_headers(role="Ambulance Staff", sub="501", ambulance_id=amb1.id, credential_id=amb1.registration_number)
    amb2_hdrs = make_auth_headers(role="Ambulance Staff", sub="502", ambulance_id=amb2.id, credential_id=amb2.registration_number)
    hosp1_hdrs = make_auth_headers(role="Hospital Staff", sub="601", hospital_id=hosp1.id, credential_id=hosp1.hospital_code)
    hosp2_hdrs = make_auth_headers(role="Hospital Staff", sub="602", hospital_id=hosp2.id, credential_id=hosp2.hospital_code)

    for staff_hdrs in (admin_hdrs, amb1_hdrs, hosp1_hdrs):
        assert (
            client.post(
                "/api/v1/incidents",
                headers=staff_hdrs,
                json={
                    "category": "ROAD_CRASH",
                    "severity": "LOW",
                    "description": "Staff cannot submit on citizen endpoint",
                    "latitude": 12.97,
                    "longitude": 77.60,
                },
            ).status_code
            == 403
        )

    # Ambulance & Hospital staff cannot approve or read unassigned incident
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=amb1_hdrs).status_code == 403
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=hosp1_hdrs).status_code == 403
    assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={}, headers=amb1_hdrs).status_code == 403
    assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={}, headers=hosp1_hdrs).status_code == 403

    # Verify, dispatch-approve, and link emergency to amb1 and hosp1
    assert client.post(f"/api/v1/incidents/{inc_id}/verify", json={}, headers=admin_hdrs).status_code == 200
    approved = client.post(f"/api/v1/incidents/{inc_id}/approve-dispatch", json={}, headers=admin_hdrs).json()
    em = db_session.query(Emergency).filter(Emergency.id == approved["emergency_id"]).first()
    em.assigned_ambulance_id = amb1.id
    em.hospital_id = hosp1.id
    db_session.commit()

    # Only amb1 and hosp1 may read the linked incident; amb2 and hosp2 remain blocked (403)
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=amb1_hdrs).status_code == 200
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=hosp1_hdrs).status_code == 200
    assert client.get("/api/v1/incidents", headers=amb1_hdrs).json()["total"] == 1
    assert client.get("/api/v1/incidents", headers=amb2_hdrs).json()["total"] == 0
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=amb2_hdrs).status_code == 403
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=hosp2_hdrs).status_code == 403


def test_ml_advisory_isolation_and_valid_contract(client: TestClient, db_session: Session):
    _, c_hdrs = _create_citizen_and_headers(db_session, "mlcit")
    _, admin_hdrs = _create_admin_headers(db_session)

    # 1. Invalid/empty telemetry rejected without fabricating predictions
    bad_ml = client.post(
        "/api/v1/ml/advisory",
        headers=admin_hdrs,
        json={
            "latitude": 12.97,
            "longitude": 77.60,
            "sensor_data": {"gsensor": [], "gyro": [], "gps_speed": []},
        },
    )
    assert bad_ml.status_code == 422

    # Citizen cannot invoke staff ML advisory endpoint
    assert (
        client.post(
            "/api/v1/ml/advisory",
            headers=c_hdrs,
            json={
                "latitude": 12.97,
                "longitude": 77.60,
                "sensor_data": {"gsensor": [[1.0, 2.0, 3.0]], "gyro": [[0.1, 0.2, 0.3]], "gps_speed": [40.0]},
            },
        ).status_code
        == 403
    )

    # 2. Positive ML advisory detection creates ONLY PENDING_VERIFICATION (no auto-verify or dispatch)
    mock_pos = MLService(predictor_instance=MockPredictor(detected=True, probability=0.91))
    with patch("app.routes.ml_advisory.ml_service", mock_pos):
        pos_resp = client.post(
            "/api/v1/ml/advisory",
            headers=admin_hdrs,
            json={
                "latitude": 12.9716,
                "longitude": 77.5946,
                "source": "ACCIDENT_SIMULATOR",
                "sensor_data": {
                    "gsensor": [[55.0, 42.0, 38.0], [60.0, 44.0, 40.0]],
                    "gyro": [[12.0, 15.0, 18.0], [11.0, 14.0, 17.0]],
                    "gps_speed": [78.0, 0.0],
                    "vehiclesize": "car",
                    "gyro_is_hd": True,
                },
            },
        )
    assert pos_resp.status_code == 201
    pos_body = pos_resp.json()
    assert pos_body["advisory_only"] is True
    assert pos_body["requires_admin_verification"] is True
    assert pos_body["incident"]["status"] == "PENDING_VERIFICATION"
    assert pos_body["incident"]["source"] == "ACCIDENT_SIMULATOR"
    assert pos_body["incident"]["emergency_id"] is None
    assert pos_body["incident"]["verified_at"] is None
    assert pos_body["incident"]["ml_advisory"]["advisory_only"] is True
    assert db_session.query(Emergency).count() == 0

    # 3. Negative ML advisory detection creates no incident and no emergency
    mock_neg = MLService(predictor_instance=MockPredictor(detected=False, probability=0.05))
    with patch("app.routes.ml_advisory.ml_service", mock_neg):
        neg_resp = client.post(
            "/api/v1/ml/advisory",
            headers=admin_hdrs,
            json={
                "latitude": 12.9716,
                "longitude": 77.5946,
                "source": "ML_TELEMETRY",
                "sensor_data": {
                    "gsensor": [[0.5, 0.3, 9.8]],
                    "gyro": [[0.01, 0.02, 0.01]],
                    "gps_speed": [35.0, 34.5],
                    "vehiclesize": "car",
                    "gyro_is_hd": False,
                },
            },
        )
    assert neg_resp.status_code == 201
    assert neg_resp.json()["incident"] is None
    assert neg_resp.json()["requires_admin_verification"] is False

    # 4. Attaching valid ML telemetry to an existing citizen incident stays purely advisory
    cit_inc = client.post(
        "/api/v1/incidents",
        headers=c_hdrs,
        json={
            "category": "ROAD_CRASH",
            "severity": "MODERATE",
            "description": "Collision reported with optional vehicle telemetry attachment.",
            "latitude": 12.97,
            "longitude": 77.60,
        },
    ).json()

    with patch("app.routes.incidents.ml_service", mock_pos):
        adv_resp = client.post(
            f"/api/v1/incidents/{cit_inc['id']}/ml-advisory",
            headers=admin_hdrs,
            json={
                "gsensor": [[40.0, 50.0, 60.0]],
                "gyro": [[5.0, 6.0, 7.0]],
                "gps_speed": [65.0, 0.0],
                "vehiclesize": "car",
                "gyro_is_hd": True,
            },
        )
    assert adv_resp.status_code == 200
    assert adv_resp.json()["status"] == "PENDING_VERIFICATION"
    assert adv_resp.json()["ml_advisory"]["accident_prediction"] is True
    assert adv_resp.json()["emergency_id"] is None


def test_input_validation_and_future_timestamp_guard(client: TestClient, db_session: Session):
    _, c_hdrs = _create_citizen_and_headers(db_session, "validator")
    future_ts = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    bad_ts = client.post(
        "/api/v1/incidents",
        headers=c_hdrs,
        json={
            "category": "ROAD_CRASH",
            "severity": "LOW",
            "description": "Valid description but invalid future timestamp.",
            "latitude": 12.97,
            "longitude": 77.60,
            "incident_timestamp": future_ts,
        },
    )
    assert bad_ts.status_code == 422

    bad_coord = client.post(
        "/api/v1/incidents",
        headers=c_hdrs,
        json={
            "category": "ROAD_CRASH",
            "severity": "LOW",
            "description": "Out of range latitude check.",
            "latitude": 120.0,
            "longitude": 77.60,
        },
    )
    assert bad_coord.status_code == 422


def test_alembic_0003_nullable_emergency_accident_round_trip(tmp_path):
    db_file = tmp_path / "m2_migration.db"
    db_url = "sqlite:///" + str(db_file).replace("\\", "/")
    alembic_ini = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))

    res_up = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", alembic_ini, "-x", f"db_url={db_url}", "upgrade", "head"],
        capture_output=True,
        text=True,
    )
    assert res_up.returncode == 0, res_up.stderr

    # Insert citizen emergency with NULL accident_id, then verify downgrade -> re-upgrade works cleanly
    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO emergencies (accident_id, status, created_at, updated_at) "
        "VALUES (NULL, 'PENDING', '2026-11-26 10:00:00', '2026-11-26 10:00:00')"
    )
    conn.commit()
    conn.close()

    for args in (
        ["downgrade", "0002_phase2_core_schema"],
        ["upgrade", "head"],
    ):
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", alembic_ini, "-x", f"db_url={db_url}", *args],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{args} failed: {res.stdout}\n{res.stderr}"
