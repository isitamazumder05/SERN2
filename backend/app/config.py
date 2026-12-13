import json
from pathlib import Path
from typing import List, Union, Optional
from urllib.parse import quote_plus
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_KNOWN_WEAK_SECRETS = {
    "secret",
    "changeme",
    "change-me",
    "replace-me",
    "jwt_secret",
    "your-secret-key",
    "supersecret",
    "default",
    "test",
    "dev-secret",
}


def validate_jwt_secret_value(secret: Optional[str]) -> str:
    """Ensure configured JWT_SECRET meets minimum length and is not a placeholder."""
    cleaned = (secret or "").strip()
    if len(cleaned) < 32:
        raise ValueError("JWT_SECRET must be at least 32 characters when production mode or JWT_REQUIRE_CONFIGURED is enabled.")
    if cleaned.lower() in _KNOWN_WEAK_SECRETS:
        raise ValueError("JWT_SECRET must not use a known placeholder value.")
    return cleaned


class Settings(BaseSettings):
    """Application configuration loaded from environment or .env file."""

    APP_NAME: str = "SERN - Smart Emergency Response Network"
    APP_ENV: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # CORS configuration
    CORS_ORIGINS: Union[str, List[str]] = ["*"]

    # Database configuration (PostgreSQL with PostGIS support or local SQLite fallback)
    DB_ENGINE: str = "sqlite"
    POSTGRES_USER: Optional[str] = None
    POSTGRES_PASSWORD: Optional[str] = None
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "sern_db"
    DATABASE_URL: Optional[str] = None
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800
    DB_SSL_MODE: Optional[str] = None

    # Twilio Live SMS Notification Credentials
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_FROM_NUMBER: Optional[str] = None

    # Fast2SMS Alternative Indian SMS Gateway
    FAST2SMS_API_KEY: Optional[str] = None

    # SMTP Real Email Dispatch Credentials
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM_EMAIL: Optional[str] = None

    # Firebase Cloud Messaging (FCM) Credentials
    FCM_SERVER_KEY: Optional[str] = None
    FCM_PROJECT_ID: Optional[str] = None

    # ML Module
    ML_MODEL_PATH: str = str(
        (Path(__file__).resolve().parents[2] / "AccidentDetectionML" / "models" / "accident_detection_final.pkl").resolve()
    )
    ML_LAZY_LOAD: bool = False

    # Dispatch behavior
    AUTO_DISPATCH_ON_VALIDATION: bool = False

    # Phase 2 security, hospital freshness & upload configuration
    JWT_SECRET: str = ""
    JWT_EXPIRE_MINUTES: int = 480
    JWT_REQUIRE_CONFIGURED: bool = False
    CAPACITY_STALE_MINUTES: int = 120
    LOCATION_STALE_MINUTES: int = 30
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024
    STORAGE_BACKEND: str = "local"  # "local" | "supabase"
    SUPABASE_URL: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None
    SUPABASE_STORAGE_BUCKET: str = "incident-evidence"

    # M6 rate limiting configuration (multi-worker shared DB table by default; optional Redis)
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_BACKEND: str = "database"  # "database" | "memory" | "redis"
    RATE_LIMIT_REDIS_URL: Optional[str] = None
    TRUST_PROXY_HEADERS: bool = False
    RATE_LIMIT_REGISTER_MAX: int = 15
    RATE_LIMIT_REGISTER_WINDOW_SECONDS: int = 60
    RATE_LIMIT_LOGIN_MAX: int = 20
    RATE_LIMIT_LOGIN_WINDOW_SECONDS: int = 60
    RATE_LIMIT_STAFF_LOGIN_MAX: int = 15
    RATE_LIMIT_STAFF_LOGIN_WINDOW_SECONDS: int = 60
    RATE_LIMIT_INCIDENT_SUBMIT_MAX: int = 20
    RATE_LIMIT_INCIDENT_SUBMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_UPLOAD_MAX: int = 20
    RATE_LIMIT_UPLOAD_WINDOW_SECONDS: int = 60
    RATE_LIMIT_OVERPASS_MAX: int = 5
    RATE_LIMIT_OVERPASS_WINDOW_SECONDS: int = 60
    RATE_LIMIT_EXPORT_MAX: int = 20
    RATE_LIMIT_EXPORT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_ML_ADVISORY_MAX: int = 20
    RATE_LIMIT_ML_ADVISORY_WINDOW_SECONDS: int = 60
    RATE_LIMIT_WS_TICKET_MAX: int = 30
    RATE_LIMIT_WS_TICKET_WINDOW_SECONDS: int = 60
    WS_TICKET_TTL_SECONDS: int = 30

    # Hospital Staff Invitation & Activation settings
    STAFF_INVITE_EXPIRE_HOURS: int = 48
    FRONTEND_BASE_URL: str = "http://localhost:5173"
    RATE_LIMIT_STAFF_INVITE_MAX: int = 20
    RATE_LIMIT_STAFF_INVITE_WINDOW_SECONDS: int = 60

    # Demonstration-only staff login configuration (NOT for production authentication).
    # Disabled by default; requires explicit DEMO_STAFF_LOGIN_ENABLED=True and populated credentials.
    DEMO_STAFF_LOGIN_ENABLED: bool = False
    DEMO_AMBULANCE_EMAIL: Optional[str] = None
    DEMO_AMBULANCE_PASSWORD: Optional[str] = None
    DEMO_AMBULANCE_ID: Optional[str] = None
    DEMO_HOSPITAL_EMAIL: Optional[str] = None
    DEMO_HOSPITAL_PASSWORD: Optional[str] = None
    DEMO_HOSPITAL_ID: Optional[str] = None
    DEMO_ADMIN_EMAIL: Optional[str] = None
    DEMO_ADMIN_PASSWORD: Optional[str] = None
    DEMO_ADMIN_ID: Optional[str] = None

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def assemble_db_url(cls, v: Optional[str], info) -> str:
        if v:
            return v
        # Check if environment specifies postgresql
        user = info.data.get("POSTGRES_USER")
        password = info.data.get("POSTGRES_PASSWORD")
        host = info.data.get("POSTGRES_HOST", "localhost")
        port = info.data.get("POSTGRES_PORT", 5432)
        db_name = info.data.get("POSTGRES_DB", "sern_db")

        if user and password:
            encoded_user = quote_plus(str(user))
            encoded_password = quote_plus(str(password))
            return f"postgresql+psycopg2://{encoded_user}:{encoded_password}@{host}:{port}/{db_name}"
        # Default local SQLite path
        return f"sqlite:///{(Path(__file__).resolve().parents[1] / 'sern.db').as_posix()}"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            if v.startswith("[") and v.endswith("]"):
                try:
                    return json.loads(v)
                except Exception:
                    pass
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        env = (self.APP_ENV or "development").strip().lower()
        if self.JWT_REQUIRE_CONFIGURED or env == "production":
            validate_jwt_secret_value(self.JWT_SECRET)

        if env == "production":
            if self.DEBUG:
                raise ValueError("DEBUG must be False when APP_ENV=production.")
            if self.DEMO_STAFF_LOGIN_ENABLED:
                raise ValueError("DEMO_STAFF_LOGIN_ENABLED must be False when APP_ENV=production.")
            if not self.RATE_LIMIT_ENABLED:
                raise ValueError("RATE_LIMIT_ENABLED must be True when APP_ENV=production.")
            db_url = (self.DATABASE_URL or "").strip().lower()
            if not db_url or db_url.startswith("sqlite"):
                raise ValueError("APP_ENV=production requires a non-SQLite DATABASE_URL (e.g. PostgreSQL).")
            origins = self.CORS_ORIGINS if isinstance(self.CORS_ORIGINS, list) else [self.CORS_ORIGINS]
            if not origins or any(str(o).strip() == "*" for o in origins):
                raise ValueError("CORS_ORIGINS must specify explicit origins and must not contain '*' when APP_ENV=production.")

        storage_backend = (self.STORAGE_BACKEND or "local").strip().lower()
        if storage_backend not in {"local", "supabase"}:
            raise ValueError("STORAGE_BACKEND must be 'local' or 'supabase'.")
        if storage_backend == "supabase":
            if not (self.SUPABASE_URL or "").strip():
                raise ValueError("SUPABASE_URL is required when STORAGE_BACKEND=supabase.")
            if not (self.SUPABASE_SERVICE_ROLE_KEY or "").strip():
                raise ValueError("SUPABASE_SERVICE_ROLE_KEY is required when STORAGE_BACKEND=supabase.")
            if not (self.SUPABASE_STORAGE_BUCKET or "").strip():
                raise ValueError("SUPABASE_STORAGE_BUCKET is required when STORAGE_BACKEND=supabase.")
        return self

    model_config = SettingsConfigDict(
        env_file=(str(Path(__file__).resolve().parents[1] / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()

