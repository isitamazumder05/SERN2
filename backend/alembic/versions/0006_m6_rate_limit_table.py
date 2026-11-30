"""Create rate_limit_entries table for multi-worker rate limiting.

Revision ID: 0006_m6_rate_limit_table
Revises: 0005_m4_hospital_handover_fields
Create Date: 2026-11-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_m6_rate_limit_table"
down_revision: Union[str, None] = "0005_m4_hospital_handover_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "rate_limit_entries" not in tables:
        op.create_table(
            "rate_limit_entries",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("bucket_key", sa.String(length=255), nullable=False),
            sa.Column("window_start", sa.Integer(), nullable=False),
            sa.Column("hit_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("bucket_key", "window_start", name="uq_rate_limit_bucket_window"),
        )
        op.create_index("ix_rate_limit_entries_id", "rate_limit_entries", ["id"], unique=False)
        op.create_index("ix_rate_limit_expires_at", "rate_limit_entries", ["expires_at"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "rate_limit_entries" in tables:
        op.drop_index("ix_rate_limit_expires_at", table_name="rate_limit_entries")
        op.drop_index("ix_rate_limit_entries_id", table_name="rate_limit_entries")
        op.drop_table("rate_limit_entries")
