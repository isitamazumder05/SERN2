"""Create hospital_staff_invitations table for secure staff onboarding.

Revision ID: 0008_m7_hospital_staff_invitations
Revises: 0007_m7_resource_onboarding
Create Date: 2026-11-29
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_m7_hospital_staff_invitations"
down_revision: Union[str, None] = "0007_m7_resource_onboarding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "hospital_staff_invitations" not in tables:
        op.create_table(
            "hospital_staff_invitations",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
            sa.Column("staff_name", sa.String(length=120), nullable=False),
            sa.Column("staff_email", sa.String(length=255), nullable=False),
            sa.Column("token_hash", sa.String(length=128), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="PENDING"),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("delivery_mode", sa.String(length=40), nullable=False, server_default="MANUAL_DEV_LINK"),
            sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("activated_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("activated_at", sa.DateTime(), nullable=True),
            sa.Column("revoked_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("revoke_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_hospital_staff_invitations_id", "hospital_staff_invitations", ["id"], unique=False)
        op.create_index("ix_hospital_staff_invitations_hospital_id", "hospital_staff_invitations", ["hospital_id"], unique=False)
        op.create_index("ix_hospital_staff_invitations_staff_email", "hospital_staff_invitations", ["staff_email"], unique=False)
        op.create_index("ix_hospital_staff_invitations_token_hash", "hospital_staff_invitations", ["token_hash"], unique=True)
        op.create_index("ix_hospital_staff_invitations_status", "hospital_staff_invitations", ["status"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "hospital_staff_invitations" in tables:
        op.drop_index("ix_hospital_staff_invitations_status", table_name="hospital_staff_invitations")
        op.drop_index("ix_hospital_staff_invitations_token_hash", table_name="hospital_staff_invitations")
        op.drop_index("ix_hospital_staff_invitations_staff_email", table_name="hospital_staff_invitations")
        op.drop_index("ix_hospital_staff_invitations_hospital_id", table_name="hospital_staff_invitations")
        op.drop_index("ix_hospital_staff_invitations_id", table_name="hospital_staff_invitations")
        op.drop_table("hospital_staff_invitations")
