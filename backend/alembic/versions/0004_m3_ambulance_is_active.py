"""Add is_active boolean flag on ambulances for administrative fleet control.

Revision ID: 0004_m3_ambulance_is_active
Revises: 0003_m2_nullable_emergency_accident
Create Date: 2026-11-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_m3_ambulance_is_active"
down_revision: Union[str, None] = "0003_m2_nullable_emergency_accident"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {col["name"] for col in insp.get_columns("ambulances")}
    indexes = {idx["name"] for idx in insp.get_indexes("ambulances")}

    if "is_active" not in cols:
        with op.batch_alter_table("ambulances") as batch_op:
            batch_op.add_column(
                sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true())
            )
    if "ix_ambulances_is_active" not in indexes:
        op.create_index("ix_ambulances_is_active", "ambulances", ["is_active"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {col["name"] for col in insp.get_columns("ambulances")}
    indexes = {idx["name"] for idx in insp.get_indexes("ambulances")}

    if "ix_ambulances_is_active" in indexes:
        op.drop_index("ix_ambulances_is_active", table_name="ambulances")
    if "is_active" in cols:
        with op.batch_alter_table("ambulances") as batch_op:
            batch_op.drop_column("is_active")
