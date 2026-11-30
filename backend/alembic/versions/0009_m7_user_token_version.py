"""Add token_version to users for immediate session revocation on password reset or deactivation.

Revision ID: 0009_m7_user_token_version
Revises: 0008_m7_hospital_staff_invitations
Create Date: 2026-11-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_m7_user_token_version"
down_revision: Union[str, None] = "0008_m7_hospital_staff_invitations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "users" in tables:
        cols = {c["name"] for c in insp.get_columns("users")}
        if "token_version" not in cols:
            with op.batch_alter_table("users") as batch_op:
                batch_op.add_column(
                    sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
                )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "users" in tables:
        cols = {c["name"] for c in insp.get_columns("users")}
        if "token_version" in cols:
            with op.batch_alter_table("users") as batch_op:
                batch_op.drop_column("token_version")
