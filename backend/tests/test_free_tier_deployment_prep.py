import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from app.config import Settings, settings
from app.services.ml_service import MLService
from app.services.upload_service import UploadService, UploadValidationError


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(220, 40, 40)).save(buf, format="PNG")
    return buf.getvalue()


def test_free_tier_defaults_and_supabase_storage_validation():
    cfg = Settings(_env_file=None)
    assert cfg.DB_POOL_SIZE == 5
    assert cfg.DB_MAX_OVERFLOW == 5
    assert cfg.STORAGE_BACKEND == "local"
    assert cfg.ML_LAZY_LOAD is False

    with pytest.raises(ValueError, match="SUPABASE_URL"):
        Settings(
            _env_file=None,
            STORAGE_BACKEND="supabase",
            SUPABASE_URL="",
            SUPABASE_SERVICE_ROLE_KEY="service-key",
        )

    with pytest.raises(ValueError, match="SUPABASE_SERVICE_ROLE_KEY"):
        Settings(
            _env_file=None,
            STORAGE_BACKEND="supabase",
            SUPABASE_URL="https://example.supabase.co",
            SUPABASE_SERVICE_ROLE_KEY="",
        )


def test_production_settings_guardrails():
    valid_secret = "A" * 40
    prod_cfg = Settings(
        _env_file=None,
        APP_ENV="production",
        DEBUG=False,
        DEMO_STAFF_LOGIN_ENABLED=False,
        RATE_LIMIT_ENABLED=True,
        JWT_SECRET=valid_secret,
        DATABASE_URL="postgresql+psycopg2://u:p@db.example.supabase.co:5432/postgres?sslmode=require",
        CORS_ORIGINS=["https://sern-app.vercel.app"],
    )
    assert prod_cfg.APP_ENV == "production"

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(
            _env_file=None,
            APP_ENV="production",
            DEBUG=False,
            DEMO_STAFF_LOGIN_ENABLED=False,
            RATE_LIMIT_ENABLED=True,
            JWT_SECRET=valid_secret,
            DATABASE_URL="postgresql+psycopg2://u:p@db.example.supabase.co:5432/postgres",
            CORS_ORIGINS=["*"],
        )


def test_supabase_storage_adapter_roundtrip_and_cleanup(monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "test-role-key")
    monkeypatch.setattr(settings, "SUPABASE_STORAGE_BUCKET", "incident-evidence")

    png_bytes = _make_png_bytes()

    post_resp = MagicMock(status_code=200)
    get_resp = MagicMock(status_code=200, content=png_bytes)
    del_resp = MagicMock(status_code=200)

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.post.return_value = post_resp
    mock_client.get.return_value = get_resp
    mock_client.request.return_value = del_resp

    with patch("app.services.upload_service.httpx.Client", return_value=mock_client):
        saved = UploadService.validate_and_store_image(
            incident_id=42,
            original_filename="crash_photo.png",
            content_type="image/png",
            data=png_bytes,
        )
        assert saved["storage_path"].startswith("incidents/42/")
        assert saved["content_type"] == "image/png"
        assert mock_client.post.called
        post_url = mock_client.post.call_args[0][0]
        assert post_url == f"https://proj.supabase.co/storage/v1/object/incident-evidence/{saved['storage_path']}"

        downloaded = UploadService.read_media_bytes(saved["storage_path"])
        assert downloaded == png_bytes

        UploadService.delete_media(saved["storage_path"])
        assert mock_client.request.called
        assert mock_client.request.call_args[0][0] == "DELETE"


def test_supabase_storage_rejects_invalid_bytes_before_upload(monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "test-role-key")

    with patch("app.services.upload_service.httpx.Client") as client_cls:
        with pytest.raises(UploadValidationError):
            UploadService.validate_and_store_image(
                incident_id=7,
                original_filename="bad.png",
                content_type="image/png",
                data=b"not-a-png",
            )
        client_cls.assert_not_called()


def test_ml_service_lazy_load_defers_init():
    svc = MLService(lazy_load=True)
    assert svc.is_available is False
