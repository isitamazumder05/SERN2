from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from app.config import settings

# Modular database configuration: support SQLite and PostgreSQL (with PostGIS)
is_sqlite = settings.DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if is_sqlite else {}
if not is_sqlite:
    ssl_mode = (settings.DB_SSL_MODE or "").strip()
    if not ssl_mode and settings.APP_ENV.strip().lower() == "production":
        ssl_mode = "require"
    if ssl_mode and "sslmode=" not in settings.DATABASE_URL.lower():
        connect_args["sslmode"] = ssl_mode

engine_kwargs = {
    "connect_args": connect_args,
    "echo": False,
    "pool_pre_ping": True,
}

if not is_sqlite:
    # Conservative connection pool parameters suitable for free-tier PostgreSQL (e.g. Supabase)
    engine_kwargs.update({
        "pool_size": max(1, int(settings.DB_POOL_SIZE)),
        "max_overflow": max(0, int(settings.DB_MAX_OVERFLOW)),
        "pool_timeout": max(1, int(settings.DB_POOL_TIMEOUT)),
        "pool_recycle": max(60, int(settings.DB_POOL_RECYCLE)),
    })

engine = create_engine(settings.DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Dependency that yields a database session and guarantees closure."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

