"""Allow nullable accident_id on emergencies for verified citizen incidents.

Revision ID: 0003_m2_nullable_emergency_accident
Revises: 0002_phase2_core_schema
Create Date: 2026-11-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_m2_nullable_emergency_accident"
down_revision: Union[str, None] = "0002_phase2_core_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {col["name"]: col for col in insp.get_columns("emergencies")}
    acc_col = cols.get("accident_id")
    if acc_col and acc_col.get("nullable") is False:
        with op.batch_alter_table("emergencies") as batch_op:
            batch_op.alter_column("accident_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("incidents"):
        bind.execute(
            sa.text(
                "UPDATE incidents SET emergency_id = NULL "
                "WHERE emergency_id IN (SELECT id FROM emergencies WHERE accident_id IS NULL)"
            )
        )
    for child in ("route_info", "notifications", "assignments"):
        if insp.has_table(child):
            bind.execute(
                sa.text(
                    f"DELETE FROM {child} "
                    "WHERE emergency_id IN (SELECT id FROM emergencies WHERE accident_id IS NULL)"
                )
            )
    bind.execute(sa.text("DELETE FROM emergencies WHERE accident_id IS NULL"))

    cols = {col["name"]: col for col in insp.get_columns("emergencies")}
    acc_col = cols.get("accident_id")
    if acc_col and acc_col.get("nullable") is True:
        with op.batch_alter_table("emergencies") as batch_op:
            batch_op.alter_column("accident_id", existing_type=sa.Integer(), nullable=False)
