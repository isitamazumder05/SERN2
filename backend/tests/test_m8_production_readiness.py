from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.models.ambulance import Ambulance
from app.models.hospital import Hospital
from app.models.user import User
from app.routes.auth import create_access_token, decode_access_token
from app.services.spatial_service import SpatialService
from app.utils.passwords import hash_password


REPO_ROOT = Path(__file__).resolve().parents[2]


def _valid_prod_kwargs(**overrides):
    base = {
        "_env_file": None,
        "APP_ENV": "production",
        "DEBUG": False,
        "DEMO_STAFF_LOGIN_ENABLED": False,
        "RATE_LIMIT_ENABLED": True,
        "DATABASE_URL": "postgresql+psycopg2://sern_user:strongpass@db.internal:5432/sern_prod",
        "CORS_ORIGINS": ["https://sern.example.com"],
        "JWT_SECRET": "a" * 40,
        "JWT_REQUIRE_CONFIGURED": True,
    }
    base.update(overrides)
    return base


def test_production_settings_fail_closed_on_unsafe_values():
    s = Settings(**_valid_prod_kwargs())
    assert s.APP_ENV == "production"

    unsafe_cases = [
        {"DEBUG": True},
        {"DEMO_STAFF_LOGIN_ENABLED": True},
        {"RATE_LIMIT_ENABLED": False},
        {"DATABASE_URL": "sqlite:///./sern.db"},
        {"CORS_ORIGINS": ["*"]},
        {"CORS_ORIGINS": ["https://sern.example.com", "*"]},
        {"JWT_SECRET": ""},
        {"JWT_SECRET": "short-secret"},
        {"JWT_SECRET": "changeme"},
    ]
    for override in unsafe_cases:
        with pytest.raises(ValidationError):
            Settings(**_valid_prod_kwargs(**override))


def test_assemble_db_url_escapes_postgres_credentials():
    s = Settings(
        _env_file=None,
        APP_ENV="development",
        POSTGRES_USER="sern@user",
        POSTGRES_PASSWORD="p@ss:word/1?2",
        POSTGRES_HOST="pg.local",
        POSTGRES_PORT=5432,
        POSTGRES_DB="sern_prod",
    )
    assert s.DATABASE_URL == "postgresql+psycopg2://sern%40user:p%40ss%3Aword%2F1%3F2@pg.local:5432/sern_prod"


def test_health_redacts_db_exception_when_debug_false(client):
    from app.routes.health import check_health

    failing_db = MagicMock()
    failing_db.execute.side_effect = RuntimeError("psycopg2: password authentication failed for internal-pg:5432")

    with patch("app.routes.health.settings.DEBUG", False):
        resp = check_health(db=failing_db)
    assert resp["status"] == "degraded"
    assert resp["database"] == "unavailable"
    assert "internal-pg" not in resp["database"]


def test_spatial_service_savepoint_recovery_when_postgis_fails(db_session):
    amb = Ambulance(
        registration_number="KA-99-PG-0001",
        ambulance_code="AMB-PG-01",
        vehicle_type="ALS",
        latitude=12.97,
        longitude=77.59,
        status="AVAILABLE",
        is_active=True,
        approval_status="APPROVED",
    )
    hosp = Hospital(
        hospital_code="HOSP-PG-01",
        name="PG Fallback Hospital",
        address="100 PG Road",
        latitude=12.98,
        longitude=77.60,
        contact_information="+91-80-12345678",
        is_active=True,
        approval_status="APPROVED",
        availability_status="OPEN",
    )
    db_session.add_all([amb, hosp])
    db_session.commit()

    orig_execute = db_session.execute

    def _fail_postgis(stmt, *args, **kwargs):
        if "ST_Distance" in str(stmt):
            raise RuntimeError("function st_distance(geography, geography) does not exist")
        return orig_execute(stmt, *args, **kwargs)

    with patch("app.services.spatial_service.settings.DATABASE_URL", "postgresql+psycopg2://u:p@localhost:5432/db"):
        with patch.object(db_session, "execute", side_effect=_fail_postgis):
            found_amb, amb_dist = SpatialService.find_nearest_ambulance(db_session, 12.971, 77.591)
            found_hosps = SpatialService.find_nearest_hospitals(db_session, 12.971, 77.591, limit=1)

    assert found_amb is not None and found_amb.ambulance_code == "AMB-PG-01"
    assert amb_dist is not None
    assert len(found_hosps) == 1 and found_hosps[0][0].hospital_code == "HOSP-PG-01"


def test_db_staff_login_not_blocked_by_demo_email_when_demo_disabled_and_tv_embedded(client, db_session):
    user = User(
        name="Prod Hospital Staff",
        email="hosp@sern.com",
        password_hash=hash_password("ProdHospPass!2026"),
        role="Hospital Staff",
        credential_id="HOSP-PROD-01",
        is_active=True,
        token_version=3,
    )
    db_session.add(user)
    db_session.commit()

    with patch("app.routes.auth.settings.DEMO_STAFF_LOGIN_ENABLED", False), patch(
        "app.routes.auth.settings.DEMO_HOSPITAL_EMAIL", "hosp@sern.com"
    ):
        res = client.post(
            "/api/auth/staff-login",
            json={
                "email": "hosp@sern.com",
                "password": "ProdHospPass!2026",
                "role": "Hospital Staff",
                "credential_id": "HOSP-PROD-01",
            },
        )
    assert res.status_code == 200, res.text
    claims = decode_access_token(res.json()["token"])
    assert claims["tv"] == 3


def test_docker_and_nginx_production_artifacts_present_and_hardened():
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in (".env", "*.db", "backend/backups/", "backend/uploads/", "backend/tests/"):
        assert pattern in dockerignore

    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY AccidentDetectionML/ml_module /app/AccidentDetectionML/ml_module" in backend_df
    assert "COPY AccidentDetectionML/models /app/AccidentDetectionML/models" in backend_df
    assert "USER sern" in backend_df
    assert "HEALTHCHECK" in backend_df

    nginx_conf = (REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "try_files $uri $uri/ /index.html;" in nginx_conf
    assert "location /api/ws" in nginx_conf
    assert "proxy_set_header Upgrade $http_upgrade;" in nginx_conf
    assert "proxy_set_header Connection $connection_upgrade;" in nginx_conf


def test_alembic_revision_lengths_and_version_column_widening(tmp_path):
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    alembic_ini = REPO_ROOT / "backend" / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    sd = ScriptDirectory.from_config(cfg)

    revisions = list(sd.walk_revisions())
    assert len(revisions) >= 9
    for rev in revisions:
        assert len(rev.revision) <= 128

    env_py = (REPO_ROOT / "backend" / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "ALEMBIC_VERSION_MAX_LENGTH = 128" in env_py
    assert "CREATE TABLE alembic_version" in env_py
    assert "ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR" in env_py

    # Fresh isolated SQLite migration 0001 -> head
    fresh_db = tmp_path / "fresh_alembic.db"
    cfg.set_section_option(cfg.config_ini_section, "x", f"db_url=sqlite:///{fresh_db.as_posix()}")
    import os
    prev = os.environ.get("ALEMBIC_DATABASE_URL")
    os.environ["ALEMBIC_DATABASE_URL"] = f"sqlite:///{fresh_db.as_posix()}"
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ALEMBIC_DATABASE_URL", None)
        else:
            os.environ["ALEMBIC_DATABASE_URL"] = prev
