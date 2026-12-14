import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
import sqlalchemy as sa
from sqlalchemy import engine_from_config, pool

ALEMBIC_VERSION_MAX_LENGTH = 128

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.database.base import Base
import app.models  # noqa: F401 - register all SQLAlchemy models

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    override = os.environ.get("ALEMBIC_DATABASE_URL") or context.get_x_argument(as_dictionary=True).get("db_url")
    return override or settings.DATABASE_URL


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=url.startswith("sqlite"),
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def ensure_alembic_version_column_width(connection) -> None:
    """
    Ensure alembic_version.version_num is at least VARCHAR(128) on non-SQLite databases
    (e.g. PostgreSQL) so descriptive revision IDs (>32 chars) never trigger StringDataRightTruncation.
    """
    if connection.dialect.name == "sqlite":
        return

    insp = sa.inspect(connection)
    if not insp.has_table("alembic_version"):
        connection.execute(
            sa.text(
                f"CREATE TABLE alembic_version ("
                f"version_num VARCHAR({ALEMBIC_VERSION_MAX_LENGTH}) NOT NULL, "
                f"CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)"
                f")"
            )
        )
    else:
        cols = {col["name"]: col for col in insp.get_columns("alembic_version")}
        col_type = cols.get("version_num", {}).get("type")
        length = getattr(col_type, "length", None)
        if length is not None and length < ALEMBIC_VERSION_MAX_LENGTH:
            connection.execute(
                sa.text(
                    f"ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR({ALEMBIC_VERSION_MAX_LENGTH})"
                )
            )

    if connection.in_transaction():
        connection.commit()


def run_migrations_online() -> None:
    url = get_database_url()
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = url

    connect_args = {}
    if not url.startswith("sqlite"):
        ssl_mode = (settings.DB_SSL_MODE or "").strip()
        if not ssl_mode and settings.APP_ENV.strip().lower() == "production":
            ssl_mode = "require"
        if ssl_mode and "sslmode=" not in url.lower():
            connect_args["sslmode"] = ssl_mode

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        ensure_alembic_version_column_width(connection)
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=url.startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
