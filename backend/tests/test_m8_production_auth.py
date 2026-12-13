from unittest.mock import patch

import pytest

from app.models.ambulance import Ambulance
from app.models.audit_log import AuditLog
from app.models.hospital import Hospital
from app.models.user import User
from app.services.admin_bootstrap_service import (
    AdminBootstrapConflictError,
    AdminBootstrapValidationError,
    bootstrap_initial_administrator,
)
from app.utils.passwords import is_argon2id_hash


def test_one_time_initial_admin_bootstrap_and_fail_closed_repeat(client, db_session):
    with pytest.raises(AdminBootstrapValidationError):
        bootstrap_initial_administrator(
            db_session,
            name="Root Admin",
            email="root.admin@sern.org",
            credential_id="ADMIN-HQ-01",
            password="short",
        )

    admin_user = bootstrap_initial_administrator(
        db_session,
        name="Root Production Admin",
        email="root.admin@sern.org",
        credential_id="ADMIN-HQ-01",
        password="BootstrapProdPassword!2026",
    )
    assert admin_user.role == "Administrator"
    assert admin_user.is_active is True
    assert is_argon2id_hash(admin_user.password_hash)

    # Repeating one-time bootstrap fails closed
    with pytest.raises(AdminBootstrapConflictError):
        bootstrap_initial_administrator(
            db_session,
            name="Second Admin",
            email="second.admin@sern.org",
            credential_id="ADMIN-HQ-02",
            password="AnotherStrongPassword!2026",
        )

    # Bootstrapped admin can log in via /api/auth/staff-login even with demo mode disabled
    with patch("app.routes.auth.settings.DEMO_STAFF_LOGIN_ENABLED", False):
        login_res = client.post(
            "/api/auth/staff-login",
            json={
                "email": "root.admin@sern.org",
                "password": "BootstrapProdPassword!2026",
                "role": "Administrator",
                "credential_id": "ADMIN-HQ-01",
            },
        )
    assert login_res.status_code == 200, login_res.text
    assert login_res.json()["demo_account"] is False

    logs = db_session.query(AuditLog).filter(AuditLog.action == "ADMIN_BOOTSTRAP_CREATED").all()
    assert len(logs) == 1
    assert "BootstrapProdPassword!2026" not in str(logs[0].after_state or "")
    assert "$argon2id$" not in str(logs[0].after_state or "")


def test_dev_direct_hospital_provisioning_rejected_in_production(client, db_session, monkeypatch):
    from app.config import settings
    from tests.conftest import make_auth_headers

    hosp = Hospital(
        hospital_code="HOSP-PROD-01",
        name="Prod Gate Hospital",
        address="10 Prod Way",
        latitude=12.97,
        longitude=77.59,
        contact_information="+91-80-11110000",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    db_session.add(hosp)
    db_session.commit()
    db_session.refresh(hosp)

    # Reproduce CI root cause: without JWT_SECRET configured, switching to APP_ENV=production fails auth (401)
    monkeypatch.setattr(settings, "JWT_SECRET", "")
    monkeypatch.setattr(settings, "APP_ENV", "development")
    ephemeral_admin_headers = make_auth_headers(role="Administrator", sub="9001", credential_id="ADMIN-HQ-2026")
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "DEMO_STAFF_LOGIN_ENABLED", False)
    assert (
        client.post(
            "/api/v1/hospital-staff/accounts",
            json={
                "hospital_id": hosp.id,
                "staff_name": "Missing Secret Staff",
                "staff_email": "nosecret@sern.org",
                "password": "StrongPass!2026",
            },
            headers=ephemeral_admin_headers,
        ).status_code
        == 401
    )

    # With a valid >=32-char production JWT_SECRET configured, admin auth succeeds and hits the 403 dev-only guard
    monkeypatch.setattr(settings, "JWT_SECRET", "m8-test-only-32-plus-char-jwt-secret-key")
    prod_admin_headers = make_auth_headers(role="Administrator", sub="9001", credential_id="ADMIN-HQ-2026")

    direct_res = client.post(
        "/api/v1/hospital-staff/accounts",
        json={
            "hospital_id": hosp.id,
            "staff_name": "Dev Only Staff",
            "staff_email": "devonly@sern.org",
            "password": "StrongPass!2026",
        },
        headers=prod_admin_headers,
    )
    assert direct_res.status_code == 403

    # Invitation onboarding remains allowed in production
    inv_res = client.post(
        "/api/v1/hospital-staff/invitations",
        json={
            "hospital_id": hosp.id,
            "staff_name": "Prod Invited Staff",
            "staff_email": "invited.prod@sern.org",
            "expires_in_hours": 24,
        },
        headers=prod_admin_headers,
    )
    assert inv_res.status_code == 201, inv_res.text


def test_ambulance_staff_provisioning_password_reset_and_deactivation(
    client, db_session, admin_headers, citizen_headers
):
    amb_approved = Ambulance(
        registration_number="KA-01-EM-8801",
        ambulance_code="AMB-PROD-01",
        vehicle_type="ALS",
        latitude=12.97,
        longitude=77.59,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    amb_pending = Ambulance(
        registration_number="KA-01-EM-8802",
        ambulance_code="AMB-PROD-02",
        vehicle_type="BLS",
        latitude=12.98,
        longitude=77.60,
        status="OFF_DUTY",
        is_active=True,
        approval_status="PENDING",
    )
    db_session.add_all([amb_approved, amb_pending])
    db_session.commit()
    db_session.refresh(amb_approved)
    db_session.refresh(amb_pending)

    # Non-admin blocked
    assert client.get("/api/v1/ambulances/staff/accounts", headers=citizen_headers).status_code == 403

    # Unapproved ambulance rejected
    assert (
        client.post(
            "/api/v1/ambulances/staff/accounts",
            json={
                "ambulance_id": amb_pending.id,
                "staff_name": "Pending Unit Medic",
                "staff_email": "pending.medic@sern.org",
                "password": "MedicPass!2026",
            },
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Approved ambulance provisioning succeeds
    prov_res = client.post(
        "/api/v1/ambulances/staff/accounts",
        json={
            "ambulance_id": amb_approved.id,
            "staff_name": "Medic Vikram",
            "staff_email": "vikram.medic@sern.org",
            "password": "MedicPass!2026",
        },
        headers=admin_headers,
    )
    assert prov_res.status_code == 201, prov_res.text
    staff_id = prov_res.json()["id"]
    assert prov_res.json()["ambulance_id"] == amb_approved.id
    assert prov_res.json()["credential_id"] == "KA-01-EM-8801"

    # Directory omits password_hash
    dir_res = client.get("/api/v1/ambulances/staff/accounts?search=vikram", headers=admin_headers)
    assert dir_res.status_code == 200
    assert len(dir_res.json()["items"]) == 1
    assert "password_hash" not in dir_res.json()["items"][0]

    # Staff logs in and accesses their bound unit
    login_res = client.post(
        "/api/auth/staff-login",
        json={
            "email": "vikram.medic@sern.org",
            "password": "MedicPass!2026",
            "role": "Ambulance Staff",
            "credential_id": "KA-01-EM-8801",
        },
    )
    assert login_res.status_code == 200, login_res.text
    old_headers = {"Authorization": f"Bearer {login_res.json()['token']}"}
    assert client.get(f"/api/v1/ambulances/{amb_approved.id}", headers=old_headers).status_code == 200

    # Password reset revokes old JWT and allows login with temporary password
    reset_res = client.post(
        f"/api/v1/ambulances/staff/accounts/{staff_id}/reset-password",
        json={"generate_temporary": True, "reason": "Rotation"},
        headers=admin_headers,
    )
    assert reset_res.status_code == 200, reset_res.text
    temp_pw = reset_res.json()["temporary_password"]
    assert temp_pw
    assert client.get(f"/api/v1/ambulances/{amb_approved.id}", headers=old_headers).status_code == 401

    login_new = client.post(
        "/api/auth/staff-login",
        json={
            "email": "vikram.medic@sern.org",
            "password": temp_pw,
            "role": "Ambulance Staff",
            "credential_id": "KA-01-EM-8801",
        },
    )
    assert login_new.status_code == 200, login_new.text
    new_headers = {"Authorization": f"Bearer {login_new.json()['token']}"}

    # Deactivate revokes session, blocks login, preserves ambulance_id
    deact_res = client.patch(
        f"/api/v1/ambulances/staff/accounts/{staff_id}/status",
        json={"is_active": False, "reason": "Off duty"},
        headers=admin_headers,
    )
    assert deact_res.status_code == 200
    assert client.get(f"/api/v1/ambulances/{amb_approved.id}", headers=new_headers).status_code == 401
    assert (
        client.post(
            "/api/auth/staff-login",
            json={
                "email": "vikram.medic@sern.org",
                "password": temp_pw,
                "role": "Ambulance Staff",
                "credential_id": "KA-01-EM-8801",
            },
        ).status_code
        == 403
    )

    db_user = db_session.query(User).filter(User.id == staff_id).first()
    db_session.refresh(db_user)
    assert db_user.ambulance_id == amb_approved.id

    # Reactivate restores access
    react_res = client.patch(
        f"/api/v1/ambulances/staff/accounts/{staff_id}/status",
        json={"is_active": True, "reason": "Back on shift"},
        headers=admin_headers,
    )
    assert react_res.status_code == 200
    assert (
        client.post(
            "/api/auth/staff-login",
            json={
                "email": "vikram.medic@sern.org",
                "password": temp_pw,
                "role": "Ambulance Staff",
                "credential_id": "KA-01-EM-8801",
            },
        ).status_code
        == 200
    )

    actions = {a.action for a in db_session.query(AuditLog).all()}
    assert {
        "AMBULANCE_STAFF_PROVISIONED",
        "AMBULANCE_STAFF_PASSWORD_RESET",
        "AMBULANCE_STAFF_DEACTIVATED",
        "AMBULANCE_STAFF_REACTIVATED",
    }.issubset(actions)


def test_simplified_ambulance_and_hospital_login_without_credential_id(client, db_session, admin_headers):
    from app.utils.passwords import hash_password

    amb = Ambulance(
        registration_number="KA-01-EM-7701",
        ambulance_code="AMB-SIMP-01",
        vehicle_type="ALS",
        latitude=12.97,
        longitude=77.59,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    hosp = Hospital(
        hospital_code="HOSP-SIMP-01",
        name="Simplified Login Hospital",
        address="55 Care Ave",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-55551111",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    db_session.add_all([amb, hosp])
    db_session.flush()

    amb_user = User(
        name="Simple Medic",
        email="simple.medic@sern.org",
        password_hash=hash_password("SimpleMedic!2026"),
        role="Ambulance Staff",
        credential_id=amb.registration_number,
        ambulance_id=amb.id,
        is_active=True,
    )
    hosp_user = User(
        name="Simple Hosp Desk",
        email="simple.hosp@sern.org",
        password_hash=hash_password("SimpleHosp!2026"),
        role="Hospital Staff",
        credential_id=hosp.hospital_code,
        hospital_id=hosp.id,
        is_active=True,
    )
    db_session.add_all([amb_user, hosp_user])
    db_session.commit()

    # Ambulance Staff logs in with only role, email, and password (no credential_id)
    amb_login = client.post(
        "/api/auth/staff-login",
        json={
            "email": "simple.medic@sern.org",
            "password": "SimpleMedic!2026",
            "role": "Ambulance Staff",
        },
    )
    assert amb_login.status_code == 200, amb_login.text
    assert amb_login.json()["user"]["ambulance_id"] == amb.id

    # Hospital Staff logs in with only role, email, and password (no credential_id)
    hosp_login = client.post(
        "/api/auth/staff-login",
        json={
            "email": "simple.hosp@sern.org",
            "password": "SimpleHosp!2026",
            "role": "Hospital Staff",
        },
    )
    assert hosp_login.status_code == 200, hosp_login.text
    assert hosp_login.json()["user"]["hospital_id"] == hosp.id

    # Administrator still requires credential_id
    admin_missing_id = client.post(
        "/api/auth/staff-login",
        json={
            "email": "admin@sern.org",
            "password": "AdminPassword!2026",
            "role": "Administrator",
        },
    )
    assert admin_missing_id.status_code == 400
