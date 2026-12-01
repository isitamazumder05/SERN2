import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.user import User
from app.routes.auth import hash_password


def _configure_demo_env(monkeypatch, enabled: bool = True) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "DEMO_STAFF_LOGIN_ENABLED", enabled)
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_EMAIL", "amb.test@sern.local")
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_PASSWORD", "AmbSecret!1")
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_ID", "KA-01-EM-1080")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_EMAIL", "hosp.test@sern.local")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_PASSWORD", "HospSecret!1")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_ID", "HOSP-BLR-01")
    monkeypatch.setattr(settings, "DEMO_ADMIN_EMAIL", "admin.test@sern.local")
    monkeypatch.setattr(settings, "DEMO_ADMIN_PASSWORD", "AdminSecret!1")
    monkeypatch.setattr(settings, "DEMO_ADMIN_ID", "ADMIN-HQ-2026")


def test_citizen_registration_and_login_succeed(client: TestClient):
    # 1. Explicit Public Citizen registration succeeds and ignores any supplied credential_id
    citizen_email = f"citizen_{uuid.uuid4().hex[:8]}@example.com"
    password = "CitizenPass!2026"

    reg_resp = client.post(
        "/api/auth/register",
        json={
            "name": "Aarav Sharma",
            "email": citizen_email,
            "password": password,
            "role": "Public Citizen",
            "credential_id": "SHOULD-NOT-PERSIST",
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["user"]["role"] == "Public Citizen"
    assert reg_data["user"]["credential_id"] is None
    assert reg_data["token"]

    # Default role when omitted is also Public Citizen (never Ambulance Staff)
    default_email = f"default_{uuid.uuid4().hex[:8]}@example.com"
    default_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Meera Iyer",
            "email": default_email,
            "password": password,
        },
    )
    assert default_reg.status_code == 201
    assert default_reg.json()["user"]["role"] == "Public Citizen"

    # Duplicate citizen registration rejected
    dup_resp = client.post(
        "/api/auth/register",
        json={
            "name": "Aarav Sharma",
            "email": citizen_email,
            "password": password,
            "role": "Public Citizen",
        },
    )
    assert dup_resp.status_code == 409

    # Valid citizen login succeeds
    login_resp = client.post(
        "/api/auth/login",
        json={
            "email": citizen_email,
            "password": password,
            "role": "Public Citizen",
        },
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["token"]

    # /api/auth/me validates Bearer token
    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["email"] == citizen_email
    assert me_resp.json()["user"]["role"] == "Public Citizen"


@pytest.mark.parametrize(
    "forbidden_role,credential_id",
    [
        ("Ambulance Staff", "KA-01-EM-1080"),
        ("Hospital Staff", "HOSP-BLR-01"),
        ("Administrator", "ADMIN-HQ-2026"),
        ("Administrator", ""),
        ("Traffic Controller", "TC-01"),
        ("SuperAdmin", None),
        ("", None),
    ],
)
def test_public_registration_rejects_staff_and_admin_roles(
    client: TestClient, forbidden_role: str, credential_id
):
    resp = client.post(
        "/api/auth/register",
        json={
            "name": "Unauthorized Staff Applicant",
            "email": f"staff_{uuid.uuid4().hex[:8]}@sern.local",
            "password": "Password123!",
            "role": forbidden_role,
            "credential_id": credential_id,
        },
    )
    assert resp.status_code == 403


def test_citizen_login_rejects_staff_db_accounts_and_role_mismatches(
    client: TestClient, db_session: Session, monkeypatch
):
    _configure_demo_env(monkeypatch, enabled=True)

    staff_email = f"db_staff_{uuid.uuid4().hex[:8]}@sern.local"
    staff_password = "StaffPassword123!"
    staff_user = User(
        name="Legacy DB Staff",
        email=staff_email,
        password_hash=hash_password(staff_password),
        role="Ambulance Staff",
        credential_id="KA-01-EM-1080",
    )
    db_session.add(staff_user)
    db_session.commit()

    # 4. Citizen login rejects an existing staff database account even with valid password
    staff_via_citizen = client.post(
        "/api/auth/login",
        json={
            "email": staff_email,
            "password": staff_password,
            "role": "Public Citizen",
        },
    )
    assert staff_via_citizen.status_code == 403

    # 5. Citizen login rejects a staff database account even when role is omitted
    staff_omitted_role = client.post(
        "/api/auth/login",
        json={
            "email": staff_email,
            "password": staff_password,
        },
    )
    assert staff_omitted_role.status_code == 403

    # Also test a valid citizen account attempting login with an incorrect role
    citizen_email = f"cit_role_{uuid.uuid4().hex[:8]}@example.com"
    citizen_password = "CitizenPass!2026"
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Role Check Citizen",
            "email": citizen_email,
            "password": citizen_password,
            "role": "Public Citizen",
        },
    )
    assert reg.status_code == 201

    # 6. Citizen login rejects incorrect role (including staff roles and arbitrary roles)
    for bad_role in ("Administrator", "Ambulance Staff", "Hospital Staff", "InvalidRole", ""):
        bad_role_resp = client.post(
            "/api/auth/login",
            json={
                "email": citizen_email,
                "password": citizen_password,
                "role": bad_role,
            },
        )
        assert bad_role_resp.status_code == 403

    # Staff roles cannot use /api/auth/login even with demo staff credentials
    demo_on_citizen_endpoint = client.post(
        "/api/auth/login",
        json={
            "email": "amb.test@sern.local",
            "password": "AmbSecret!1",
            "role": "Ambulance Staff",
        },
    )
    assert demo_on_citizen_endpoint.status_code == 403


def test_all_demo_staff_roles_login_and_reject_invalid_inputs(client: TestClient, monkeypatch):
    _configure_demo_env(monkeypatch, enabled=True)

    # 7. All three configured demo staff accounts can log in + verify /api/auth/me
    for role, email, password, cred_id in [
        ("Ambulance Staff", "amb.test@sern.local", "AmbSecret!1", "KA-01-EM-1080"),
        ("Hospital Staff", "hosp.test@sern.local", "HospSecret!1", "HOSP-BLR-01"),
        ("Administrator", "admin.test@sern.local", "AdminSecret!1", "ADMIN-HQ-2026"),
    ]:
        ok_resp = client.post(
            "/api/auth/staff-login",
            json={
                "email": email,
                "password": password,
                "role": role,
                "credential_id": cred_id,
            },
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["user"]["role"] == role
        assert body["user"]["credential_id"] == cred_id
        assert body["demo_account"] is True

        me_resp = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {body['token']}"},
        )
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["role"] == role
        assert me_resp.json()["user"]["credential_id"] == cred_id

    # 8. Incorrect staff email, password, role, or identifier is rejected
    wrong_email = client.post(
        "/api/auth/staff-login",
        json={
            "email": "other.test@sern.local",
            "password": "AmbSecret!1",
            "role": "Ambulance Staff",
            "credential_id": "KA-01-EM-1080",
        },
    )
    assert wrong_email.status_code == 401

    wrong_password = client.post(
        "/api/auth/staff-login",
        json={
            "email": "amb.test@sern.local",
            "password": "WrongPassword!",
            "role": "Ambulance Staff",
            "credential_id": "KA-01-EM-1080",
        },
    )
    assert wrong_password.status_code == 401

    wrong_id = client.post(
        "/api/auth/staff-login",
        json={
            "email": "amb.test@sern.local",
            "password": "AmbSecret!1",
            "role": "Ambulance Staff",
            "credential_id": "WRONG-ID",
        },
    )
    assert wrong_id.status_code == 401

    role_mismatch = client.post(
        "/api/auth/staff-login",
        json={
            "email": "amb.test@sern.local",
            "password": "AmbSecret!1",
            "role": "Hospital Staff",
            "credential_id": "KA-01-EM-1080",
        },
    )
    assert role_mismatch.status_code == 401

    unsupported_role = client.post(
        "/api/auth/staff-login",
        json={
            "email": "amb.test@sern.local",
            "password": "AmbSecret!1",
            "role": "Public Citizen",
            "credential_id": "KA-01-EM-1080",
        },
    )
    assert unsupported_role.status_code == 400


def test_demo_staff_login_disabled_and_missing_config_rejected(client: TestClient, monkeypatch):
    from app.config import settings

    # 9. Demo staff login is rejected when DEMO_STAFF_LOGIN_ENABLED=False
    _configure_demo_env(monkeypatch, enabled=False)
    disabled_resp = client.post(
        "/api/auth/staff-login",
        json={
            "email": "amb.test@sern.local",
            "password": "AmbSecret!1",
            "role": "Ambulance Staff",
            "credential_id": "KA-01-EM-1080",
        },
    )
    assert disabled_resp.status_code == 403

    # 10. Missing/blank demo configuration does not silently permit authentication
    monkeypatch.setattr(settings, "DEMO_STAFF_LOGIN_ENABLED", True)
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_EMAIL", None)
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_PASSWORD", None)
    monkeypatch.setattr(settings, "DEMO_AMBULANCE_ID", None)
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_EMAIL", "")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_PASSWORD", "")
    monkeypatch.setattr(settings, "DEMO_HOSPITAL_ID", "")
    monkeypatch.setattr(settings, "DEMO_ADMIN_EMAIL", "   ")
    monkeypatch.setattr(settings, "DEMO_ADMIN_PASSWORD", "   ")
    monkeypatch.setattr(settings, "DEMO_ADMIN_ID", "   ")

    for role, email, pwd, cid in [
        ("Ambulance Staff", "amb.test@sern.local", "AmbSecret!1", "KA-01-EM-1080"),
        ("Hospital Staff", "hosp.test@sern.local", "HospSecret!1", "HOSP-BLR-01"),
        ("Administrator", "admin.test@sern.local", "AdminSecret!1", "ADMIN-HQ-2026"),
    ]:
        missing_cfg_resp = client.post(
            "/api/auth/staff-login",
            json={
                "email": email,
                "password": pwd,
                "role": role,
                "credential_id": cid,
            },
        )
        assert missing_cfg_resp.status_code == 503
