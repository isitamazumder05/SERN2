"""Add hospital acceptance and patient handover tracking fields to emergencies.

Revision ID: 0005_m4_hospital_handover_fields
Revises: 0004_m3_ambulance_is_active
Create Date: 2026-11-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_m4_hospital_handover_fields"
down_revision: Union[str, None] = "0004_m3_ambulance_is_active"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {col["name"] for col in insp.get_columns("emergencies")}

    with op.batch_alter_table("emergencies") as batch_op:
        if "hospital_acceptance_status" not in cols:
            batch_op.add_column(
                sa.Column(
                    "hospital_acceptance_status",
                    sa.String(length=30),
                    nullable=False,
                    server_default="NOT_ASSIGNED",
                )
            )
        if "hospital_acceptance_notes" not in cols:
            batch_op.add_column(sa.Column("hospital_acceptance_notes", sa.Text(), nullable=True))
        if "hospital_responded_by_user_id" not in cols:
            batch_op.add_column(sa.Column("hospital_responded_by_user_id", sa.Integer(), nullable=True))
        if "hospital_responded_at" not in cols:
            batch_op.add_column(sa.Column("hospital_responded_at", sa.DateTime(), nullable=True))
        if "handover_confirmed_by_user_id" not in cols:
            batch_op.add_column(sa.Column("handover_confirmed_by_user_id", sa.Integer(), nullable=True))
        if "handover_at" not in cols:
            batch_op.add_column(sa.Column("handover_at", sa.DateTime(), nullable=True))
        if "handover_notes" not in cols:
            batch_op.add_column(sa.Column("handover_notes", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {col["name"] for col in insp.get_columns("emergencies")}

    with op.batch_alter_table("emergencies") as batch_op:
        for col in (
            "handover_notes",
            "handover_at",
            "handover_confirmed_by_user_id",
            "hospital_responded_at",
            "hospital_responded_by_user_id",
            "hospital_acceptance_notes",
            "hospital_acceptance_status",
        ):
            if col in cols:
                batch_op.drop_column(col)
