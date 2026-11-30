from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from app.models.audit_log import AuditLog
from app.models.hospital import Hospital
from app.models.hospital_staff_invitation import HospitalStaffInvitation
from app.models.user import User
from app.utils.datetime_utils import utc_now
from app.utils.passwords import hash_password, is_argon2id_hash
from tests.conftest import make_auth_headers


def _extract_token(one_time_url: str) -> str:
    parsed = urlparse(one_time_url)
    return parse_qs(parsed.query)["token"][0]


def test_hospital_staff_invitation_lifecycle_activation_and_login(
    client, db_session, admin_headers, citizen_headers
):
    hosp_a = Hospital(
        hospital_code="HOSP-ONB-A",
        name="Onboard Hospital A",
        address="101 Care Ave",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-11112222",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    hosp_b = Hospital(
        hospital_code="HOSP-ONB-B",
        name="Onboard Hospital B",
        address="202 Care Ave",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-33334444",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    unapproved_hosp = Hospital(
        hospital_code="HOSP-ONB-PEND",
        name="Pending Hospital",
        address="303 Care Ave",
        latitude=12.99,
        longitude=77.61,
        contact_information="+91-80-55556666",
        is_active=False,
        approval_status="SUBMITTED",
        availability_status="UNKNOWN",
    )
    existing_user = User(
        name="Existing User",
        email="existing.staff@sern.local",
        password_hash=hash_password("ExistingPass!2026"),
        role="Hospital Staff",
        credential_id="HOSP-ONB-B",
        is_active=True,
    )
    db_session.add_all([hosp_a, hosp_b, unapproved_hosp, existing_user])
    db_session.commit()
    db_session.refresh(hosp_a)
    db_session.refresh(hosp_b)
    db_session.refresh(unapproved_hosp)
    db_session.refresh(existing_user)
    existing_user.hospital_id = hosp_b.id
    hosp_b.registered_by_user_id = existing_user.id
    db_session.commit()

    # Non-admin cannot access overview or create invitations
    assert client.get("/api/v1/hospital-staff/overview", headers=citizen_headers).status_code == 403
    assert (
        client.post(
            "/api/v1/hospital-staff/invitations",
            json={"hospital_id": hosp_a.id, "staff_name": "Unauthorized", "staff_email": "unauth@sern.local"},
            headers=citizen_headers,
        ).status_code
        == 403
    )

    # Unapproved or missing hospital rejected
    assert (
        client.post(
            "/api/v1/hospital-staff/invitations",
            json={"hospital_id": 9999, "staff_name": "Bad Hosp", "staff_email": "bad1@sern.local"},
            headers=admin_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/hospital-staff/invitations",
            json={"hospital_id": unapproved_hosp.id, "staff_name": "Pending Hosp", "staff_email": "bad2@sern.local"},
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Duplicate active email rejected
    assert (
        client.post(
            "/api/v1/hospital-staff/invitations",
            json={"hospital_id": hosp_a.id, "staff_name": "Dup", "staff_email": "existing.staff@sern.local"},
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Create valid invitation for Hospital A
    create_res = client.post(
        "/api/v1/hospital-staff/invitations",
        json={
            "hospital_id": hosp_a.id,
            "staff_name": "Dr. Kavya Rao",
            "staff_email": "kavya.rao@hospital-a.org",
        },
        headers=admin_headers,
    )
    assert create_res.status_code == 201, create_res.text
    inv_body = create_res.json()
    assert inv_body["status"] == "PENDING"
    assert inv_body["requires_manual_delivery"] is True
    raw_token = _extract_token(inv_body["one_time_activation_url"])

    # GET list/detail never expose raw token
    list_res = client.get("/api/v1/hospital-staff/invitations", headers=admin_headers)
    assert list_res.status_code == 200
    assert list_res.json()[0]["one_time_activation_url"] is None

    # Validate token
    val_res = client.get(f"/api/v1/hospital-staff/activate/validate?token={raw_token}")
    assert val_res.status_code == 200
    assert val_res.json()["hospital_code"] == "HOSP-ONB-A"

    # Malformed or unknown tokens rejected
    assert client.get("/api/v1/hospital-staff/activate/validate?token=short").status_code == 400
    assert client.get("/api/v1/hospital-staff/activate/validate?token=unknown_token_value_1234567890").status_code == 404

    # Manipulated payload attempting to override role or hospital_id rejected
    tamper_res = client.post(
        "/api/v1/hospital-staff/activate",
        json={
            "token": raw_token,
            "password": "StrongStaffPass!2026",
            "role": "Administrator",
            "hospital_id": hosp_b.id,
        },
    )
    assert tamper_res.status_code == 422

    # Activate account with own password
    act_res = client.post(
        "/api/v1/hospital-staff/activate",
        json={"token": raw_token, "password": "StrongStaffPass!2026"},
    )
    assert act_res.status_code == 200, act_res.text
    act_body = act_res.json()
    assert act_body["role"] == "Hospital Staff"
    assert act_body["hospital_id"] == hosp_a.id
    assert act_body["hospital_code"] == "HOSP-ONB-A"

    # Verify Argon2id hash and no raw token in DB/audit logs
    new_user = db_session.query(User).filter(User.email == "kavya.rao@hospital-a.org").first()
    assert new_user is not None
    assert is_argon2id_hash(new_user.password_hash)
    assert new_user.hospital_id == hosp_a.id

    audit_rows = db_session.query(AuditLog).all()
    assert all(raw_token not in str(a.after_state or "") for a in audit_rows)

    # Replayed token rejected
    replay_res = client.post(
        "/api/v1/hospital-staff/activate",
        json={"token": raw_token, "password": "AnotherPassword!2026"},
    )
    assert replay_res.status_code == 409

    # Newly activated staff signs in via /api/auth/staff-login
    login_res = client.post(
        "/api/auth/staff-login",
        json={
            "email": "kavya.rao@hospital-a.org",
            "password": "StrongStaffPass!2026",
            "role": "Hospital Staff",
            "credential_id": "HOSP-ONB-A",
        },
    )
    assert login_res.status_code == 200, login_res.text
    staff_token = login_res.json()["token"]
    staff_headers = {"Authorization": f"Bearer {staff_token}"}

    # Staff retrieves assigned hospital and updates own capacity
    my_hosp = client.get("/api/v1/hospital-staff/my-hospital", headers=staff_headers)
    assert my_hosp.status_code == 200
    assert my_hosp.json()["hospital_code"] == "HOSP-ONB-A"

    cap_res = client.patch(
        f"/api/v1/hospitals/{hosp_a.id}/capacity",
        json={
            "general_beds_total": 30,
            "general_beds_available": 18,
            "icu_beds_total": 8,
            "icu_beds_available": 4,
            "trauma_capacity_total": 4,
            "trauma_capacity_available": 2,
            "availability_status": "OPEN",
            "note": "Initial shift check-in",
        },
        headers=staff_headers,
    )
    assert cap_res.status_code == 200

    # Hospital A staff cannot modify Hospital B, access Hospital B private record, or reassign self
    assert (
        client.patch(
            f"/api/v1/hospitals/{hosp_b.id}/capacity",
            json={
                "general_beds_total": 10,
                "general_beds_available": 5,
                "icu_beds_total": 2,
                "icu_beds_available": 1,
                "trauma_capacity_total": 2,
                "trauma_capacity_available": 1,
                "availability_status": "OPEN",
            },
            headers=staff_headers,
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/hospitals/{hosp_b.id}", headers=staff_headers).status_code == 403
    assert (
        client.post(
            f"/api/v1/hospitals/{hosp_b.id}/assign-staff",
            json={"user_id": new_user.id, "reassign": True},
            headers=staff_headers,
        ).status_code
        == 403
    )


def test_hospital_staff_invitation_revoke_expiry_and_reissue(client, db_session, admin_headers):
    hosp = Hospital(
        hospital_code="HOSP-REV-1",
        name="Revoke Test Hospital",
        address="404 Care Rd",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-77778888",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    db_session.add(hosp)
    db_session.commit()
    db_session.refresh(hosp)

    # Create & revoke
    res1 = client.post(
        "/api/v1/hospital-staff/invitations",
        json={"hospital_id": hosp.id, "staff_name": "Dr. Revoke", "staff_email": "rev@hospital.org"},
        headers=admin_headers,
    )
    assert res1.status_code == 201
    inv1_id = res1.json()["id"]
    tok1 = _extract_token(res1.json()["one_time_activation_url"])

    rev_res = client.post(
        f"/api/v1/hospital-staff/invitations/{inv1_id}/revoke",
        json={"reason": "Role cancelled"},
        headers=admin_headers,
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["status"] == "REVOKED"
    assert client.get(f"/api/v1/hospital-staff/activate/validate?token={tok1}").status_code == 410

    # Reissue creates a fresh valid invitation
    reissue_res = client.post(
        f"/api/v1/hospital-staff/invitations/{inv1_id}/reissue",
        headers=admin_headers,
    )
    assert reissue_res.status_code == 200
    inv2_id = reissue_res.json()["id"]
    tok2 = _extract_token(reissue_res.json()["one_time_activation_url"])

    # Force expiry on inv2
    inv2_row = db_session.query(HospitalStaffInvitation).filter(HospitalStaffInvitation.id == inv2_id).first()
    inv2_row.expires_at = utc_now() - timedelta(minutes=5)
    db_session.commit()

    assert client.get(f"/api/v1/hospital-staff/activate/validate?token={tok2}").status_code == 410
    assert (
        client.post(
            "/api/v1/hospital-staff/activate",
            json={"token": tok2, "password": "ValidPassword!2026"},
        ).status_code
        == 410
    )

    actions = {a.action for a in db_session.query(AuditLog).all()}
    assert {
        "HOSPITAL_STAFF_INVITATION_CREATED",
        "HOSPITAL_STAFF_INVITATION_REVOKED",
        "HOSPITAL_STAFF_INVITATION_REISSUED",
    }.issubset(actions)


def test_direct_hospital_staff_provisioning_dev_only_and_security(
    client, db_session, admin_headers, citizen_headers, monkeypatch
):
    from app.config import settings

    hosp_a = Hospital(
        hospital_code="HOSP-DIR-A",
        name="Direct Hospital A",
        address="10 Direct St",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-12121212",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    hosp_b = Hospital(
        hospital_code="HOSP-DIR-B",
        name="Direct Hospital B",
        address="20 Direct St",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-34343434",
        is_active=True,
        approval_status="APPROVED",
        availability_status="UNKNOWN",
    )
    db_session.add_all([hosp_a, hosp_b])
    db_session.commit()
    db_session.refresh(hosp_a)
    db_session.refresh(hosp_b)

    # Non-administrator rejected
    assert (
        client.post(
            "/api/v1/hospital-staff/accounts",
            json={
                "hospital_id": hosp_a.id,
                "staff_name": "Unauthorized Staff",
                "staff_email": "unauth.dir@sern.local",
                "password": "DirectPass!2026",
            },
            headers=citizen_headers,
        ).status_code
        == 403
    )

    # Production mode fails closed when demo mode is off (configure >=32-char JWT_SECRET for strict prod auth)
    monkeypatch.setattr(settings, "JWT_SECRET", "m7-test-only-32-plus-char-jwt-secret-key")
    prod_admin_headers = make_auth_headers(role="Administrator", sub="9001", credential_id="ADMIN-HQ-2026")
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "DEMO_STAFF_LOGIN_ENABLED", False)
    assert (
        client.post(
            "/api/v1/hospital-staff/accounts",
            json={
                "hospital_id": hosp_a.id,
                "staff_name": "Prod Blocked",
                "staff_email": "prod.dir@sern.local",
                "password": "DirectPass!2026",
            },
            headers=prod_admin_headers,
        ).status_code
        == 403
    )

    # Restore local development mode for remaining dev-provisioning checks
    monkeypatch.setattr(settings, "APP_ENV", "development")
    admin_headers = make_auth_headers(role="Administrator", sub="9001", credential_id="ADMIN-HQ-2026")

    # Tampered extra fields rejected
    assert (
        client.post(
            "/api/v1/hospital-staff/accounts",
            json={
                "hospital_id": hosp_a.id,
                "staff_name": "Tamper",
                "staff_email": "tamper.dir@sern.local",
                "password": "DirectPass!2026",
                "role": "Administrator",
            },
            headers=admin_headers,
        ).status_code
        == 422
    )

    # Administrator creates direct Hospital Staff account for Hospital A
    create_res = client.post(
        "/api/v1/hospital-staff/accounts",
        json={
            "hospital_id": hosp_a.id,
            "staff_name": "Dr. Direct Alpha",
            "staff_email": "direct.alpha@sern.local",
            "password": "DirectAlphaPass!2026",
        },
        headers=admin_headers,
    )
    assert create_res.status_code == 201, create_res.text
    body = create_res.json()
    assert body["role"] == "Hospital Staff"
    assert body["hospital_id"] == hosp_a.id
    assert body["hospital_code"] == "HOSP-DIR-A"
    assert body["is_active"] is True
    assert "password_hash" not in body
    assert "password" not in body

    user_row = db_session.query(User).filter(User.email == "direct.alpha@sern.local").first()
    assert user_row is not None
    assert is_argon2id_hash(user_row.password_hash)

    # Duplicate email and already-bound hospital rejected
    assert (
        client.post(
            "/api/v1/hospital-staff/accounts",
            json={
                "hospital_id": hosp_b.id,
                "staff_name": "Dup Email",
                "staff_email": "direct.alpha@sern.local",
                "password": "DirectAlphaPass!2026",
            },
            headers=admin_headers,
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/hospital-staff/accounts",
            json={
                "hospital_id": hosp_a.id,
                "staff_name": "Dup Hospital",
                "staff_email": "second.alpha@sern.local",
                "password": "DirectAlphaPass!2026",
            },
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Newly created staff logs in and can only update Hospital A
    login_res = client.post(
        "/api/auth/staff-login",
        json={
            "email": "direct.alpha@sern.local",
            "password": "DirectAlphaPass!2026",
            "role": "Hospital Staff",
            "credential_id": "HOSP-DIR-A",
        },
    )
    assert login_res.status_code == 200, login_res.text
    staff_headers = {"Authorization": f"Bearer {login_res.json()['token']}"}

    assert client.get("/api/v1/hospital-staff/my-hospital", headers=staff_headers).json()["hospital_code"] == "HOSP-DIR-A"
    assert client.get(f"/api/v1/hospitals/{hosp_b.id}", headers=staff_headers).status_code == 403
    assert (
        client.patch(
            f"/api/v1/hospitals/{hosp_b.id}/capacity",
            json={
                "general_beds_total": 10,
                "general_beds_available": 5,
                "icu_beds_total": 2,
                "icu_beds_available": 1,
                "trauma_capacity_total": 2,
                "trauma_capacity_available": 1,
                "availability_status": "OPEN",
            },
            headers=staff_headers,
        ).status_code
        == 403
    )

    audit_actions = {a.action for a in db_session.query(AuditLog).all()}
    assert "HOSPITAL_STAFF_DIRECT_PROVISIONED" in audit_actions
    assert "HOSPITAL_STAFF_BINDING_ESTABLISHED" in audit_actions
    assert all("DirectAlphaPass!2026" not in str(a.after_state or "") for a in db_session.query(AuditLog).all())


def test_hospital_staff_directory_password_reset_and_deactivation(
    client, db_session, admin_headers, citizen_headers
):
    hosp_a = Hospital(
        hospital_code="HOSP-MGT-A",
        name="Management Hospital A",
        address="10 Health Blvd",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-10001000",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    hosp_b = Hospital(
        hospital_code="HOSP-MGT-B",
        name="Management Hospital B",
        address="20 Health Blvd",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-20002000",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    amb_user = User(
        name="Ambulance Operator",
        email="amb.mgt@sern.local",
        password_hash=hash_password("AmbPass!2026"),
        role="Ambulance Staff",
        credential_id="AMB-MGT-01",
        is_active=True,
    )
    db_session.add_all([hosp_a, hosp_b, amb_user])
    db_session.commit()
    db_session.refresh(hosp_a)
    db_session.refresh(hosp_b)
    db_session.refresh(amb_user)

    # Create two hospital staff accounts via direct provisioning
    for payload in [
        {
            "hospital_id": hosp_a.id,
            "staff_name": "Dr. Kavya Rao",
            "staff_email": "kavya.mgt@sern.local",
            "password": "InitialPass!2026",
        },
        {
            "hospital_id": hosp_b.id,
            "staff_name": "Dr. Arjun Nair",
            "staff_email": "arjun.mgt@sern.local",
            "password": "InitialPass!2026",
        },
    ]:
        res = client.post("/api/v1/hospital-staff/accounts", json=payload, headers=admin_headers)
        assert res.status_code == 201, res.text

    # Non-admin blocked from directory, reset, and status
    assert client.get("/api/v1/hospital-staff/accounts", headers=citizen_headers).status_code == 403

    # Directory lists both without password hashes
    dir_res = client.get("/api/v1/hospital-staff/accounts", headers=admin_headers)
    assert dir_res.status_code == 200, dir_res.text
    items = dir_res.json()["items"]
    assert len(items) == 2
    assert all("password_hash" not in item for item in items)

    # Search, hospital filter, status filter
    search_res = client.get("/api/v1/hospital-staff/accounts?search=kavya", headers=admin_headers)
    assert search_res.status_code == 200
    assert [i["email"] for i in search_res.json()["items"]] == ["kavya.mgt@sern.local"]

    hosp_res = client.get(f"/api/v1/hospital-staff/accounts?hospital_id={hosp_b.id}", headers=admin_headers)
    assert hosp_res.status_code == 200
    assert [i["email"] for i in hosp_res.json()["items"]] == ["arjun.mgt@sern.local"]

    kavya_id = search_res.json()["items"][0]["id"]

    # Non-Hospital Staff target rejected
    assert (
        client.post(
            f"/api/v1/hospital-staff/accounts/{amb_user.id}/reset-password",
            json={"generate_temporary": True},
            headers=admin_headers,
        ).status_code
        == 403
    )

    # Log Kavya in before password reset to obtain an active JWT
    login_before = client.post(
        "/api/auth/staff-login",
        json={
            "email": "kavya.mgt@sern.local",
            "password": "InitialPass!2026",
            "role": "Hospital Staff",
            "credential_id": "HOSP-MGT-A",
        },
    )
    assert login_before.status_code == 200, login_before.text
    old_kavya_headers = {"Authorization": f"Bearer {login_before.json()['token']}"}
    assert client.get("/api/v1/hospital-staff/my-hospital", headers=old_kavya_headers).status_code == 200

    # Weak manual password rejected
    assert (
        client.post(
            f"/api/v1/hospital-staff/accounts/{kavya_id}/reset-password",
            json={"new_password": "onlyletters", "generate_temporary": False},
            headers=admin_headers,
        ).status_code
        == 422
    )

    # Manual password reset succeeds, uses Argon2id, and revokes prior session
    reset_manual = client.post(
        f"/api/v1/hospital-staff/accounts/{kavya_id}/reset-password",
        json={
            "new_password": "UpdatedPass!2026",
            "generate_temporary": False,
            "reason": "Shift password rotation",
        },
        headers=admin_headers,
    )
    assert reset_manual.status_code == 200, reset_manual.text
    assert reset_manual.json()["sessions_revoked"] is True
    assert reset_manual.json()["temporary_password"] is None

    db_kavya = db_session.query(User).filter(User.id == kavya_id).first()
    db_session.refresh(db_kavya)
    assert is_argon2id_hash(db_kavya.password_hash)
    assert db_kavya.hospital_id == hosp_a.id
    assert db_kavya.role == "Hospital Staff"

    # Old JWT immediately revoked
    revoked_check = client.get("/api/v1/hospital-staff/my-hospital", headers=old_kavya_headers)
    assert revoked_check.status_code == 401

    # Old password rejected, new password succeeds
    assert (
        client.post(
            "/api/auth/staff-login",
            json={
                "email": "kavya.mgt@sern.local",
                "password": "InitialPass!2026",
                "role": "Hospital Staff",
                "credential_id": "HOSP-MGT-A",
            },
        ).status_code
        == 401
    )
    login_after_manual = client.post(
        "/api/auth/staff-login",
        json={
            "email": "kavya.mgt@sern.local",
            "password": "UpdatedPass!2026",
            "role": "Hospital Staff",
            "credential_id": "HOSP-MGT-A",
        },
    )
    assert login_after_manual.status_code == 200, login_after_manual.text

    # Generate temporary password reset
    reset_temp = client.post(
        f"/api/v1/hospital-staff/accounts/{kavya_id}/reset-password",
        json={"generate_temporary": True, "reason": "Emergency temp reset"},
        headers=admin_headers,
    )
    assert reset_temp.status_code == 200, reset_temp.text
    temp_pw = reset_temp.json()["temporary_password"]
    assert temp_pw and len(temp_pw) >= 12

    login_temp = client.post(
        "/api/auth/staff-login",
        json={
            "email": "kavya.mgt@sern.local",
            "password": temp_pw,
            "role": "Hospital Staff",
            "credential_id": "HOSP-MGT-A",
        },
    )
    assert login_temp.status_code == 200, login_temp.text
    temp_headers = {"Authorization": f"Bearer {login_temp.json()['token']}"}

    # Deactivate account -> revokes active session and blocks login while preserving hospital binding
    deact_res = client.patch(
        f"/api/v1/hospital-staff/accounts/{kavya_id}/status",
        json={"is_active": False, "reason": "Operator offboarding"},
        headers=admin_headers,
    )
    assert deact_res.status_code == 200, deact_res.text
    assert deact_res.json()["is_active"] is False
    assert deact_res.json()["hospital_id"] == hosp_a.id
    assert deact_res.json()["sessions_revoked"] is True

    assert client.get("/api/v1/hospital-staff/my-hospital", headers=temp_headers).status_code == 401
    assert (
        client.post(
            "/api/auth/staff-login",
            json={
                "email": "kavya.mgt@sern.local",
                "password": temp_pw,
                "role": "Hospital Staff",
                "credential_id": "HOSP-MGT-A",
            },
        ).status_code
        in (401, 403)
    )

    deact_list = client.get("/api/v1/hospital-staff/accounts?status=deactivated", headers=admin_headers)
    assert deact_list.status_code == 200
    assert [i["email"] for i in deact_list.json()["items"]] == ["kavya.mgt@sern.local"]

    # Reactivation blocked if assigned hospital is inactive
    hosp_a.is_active = False
    db_session.commit()
    assert (
        client.patch(
            f"/api/v1/hospital-staff/accounts/{kavya_id}/status",
            json={"is_active": True},
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Restore hospital and reactivate
    hosp_a.is_active = True
    db_session.commit()
    react_res = client.patch(
        f"/api/v1/hospital-staff/accounts/{kavya_id}/status",
        json={"is_active": True, "reason": "Returned to duty"},
        headers=admin_headers,
    )
    assert react_res.status_code == 200, react_res.text
    assert react_res.json()["is_active"] is True
    assert react_res.json()["hospital_id"] == hosp_a.id

    login_reactivated = client.post(
        "/api/auth/staff-login",
        json={
            "email": "kavya.mgt@sern.local",
            "password": temp_pw,
            "role": "Hospital Staff",
            "credential_id": "HOSP-MGT-A",
        },
    )
    assert login_reactivated.status_code == 200, login_reactivated.text

    # Audit log verification without leaking passwords or hashes
    logs = db_session.query(AuditLog).all()
    actions = {a.action for a in logs}
    assert "HOSPITAL_STAFF_PASSWORD_RESET" in actions
    assert "HOSPITAL_STAFF_DEACTIVATED" in actions
    assert "HOSPITAL_STAFF_REACTIVATED" in actions
    for entry in logs:
        serialized = f"{entry.before_state or ''}{entry.after_state or ''}"
        assert "UpdatedPass!2026" not in serialized
        assert temp_pw not in serialized
        assert "$argon2id$" not in serialized
