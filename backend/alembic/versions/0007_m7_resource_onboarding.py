"""Add resource onboarding fields and resource_request_events timeline table.

Revision ID: 0007_m7_resource_onboarding
Revises: 0006_m6_rate_limit_table
Create Date: 2026-11-29
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_m7_resource_onboarding"
down_revision: Union[str, None] = "0006_m6_rate_limit_table"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "ambulances" in tables:
        amb_cols = {c["name"] for c in insp.get_columns("ambulances")}
        with op.batch_alter_table("ambulances") as batch_op:
            if "base_location" not in amb_cols:
                batch_op.add_column(sa.Column("base_location", sa.String(length=255), nullable=True))
            if "contact_details" not in amb_cols:
                batch_op.add_column(sa.Column("contact_details", sa.String(length=255), nullable=True))
            if "supporting_info" not in amb_cols:
                batch_op.add_column(sa.Column("supporting_info", sa.Text(), nullable=True))
            if "registered_by_user_id" not in amb_cols:
                batch_op.add_column(sa.Column("registered_by_user_id", sa.Integer(), nullable=True))
                batch_op.create_index("ix_ambulances_registered_by_user_id", ["registered_by_user_id"], unique=False)

    if "hospitals" in tables:
        hosp_cols = {c["name"] for c in insp.get_columns("hospitals")}
        with op.batch_alter_table("hospitals") as batch_op:
            if "representative_name" not in hosp_cols:
                batch_op.add_column(sa.Column("representative_name", sa.String(length=150), nullable=True))
            if "supporting_info" not in hosp_cols:
                batch_op.add_column(sa.Column("supporting_info", sa.Text(), nullable=True))

    if "resource_request_events" not in tables:
        op.create_table(
            "resource_request_events",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("resource_type", sa.String(length=30), nullable=False),
            sa.Column("resource_id", sa.Integer(), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), nullable=True),
            sa.Column("actor_role", sa.String(length=50), nullable=False),
            sa.Column("from_status", sa.String(length=40), nullable=True),
            sa.Column("to_status", sa.String(length=40), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_resource_request_events_id", "resource_request_events", ["id"], unique=False)
        op.create_index("ix_resource_request_events_resource_type", "resource_request_events", ["resource_type"], unique=False)
        op.create_index("ix_resource_request_events_resource_id", "resource_request_events", ["resource_id"], unique=False)
        op.create_index("ix_resource_events_type_id", "resource_request_events", ["resource_type", "resource_id"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "resource_request_events" in tables:
        op.drop_index("ix_resource_events_type_id", table_name="resource_request_events")
        op.drop_index("ix_resource_request_events_resource_id", table_name="resource_request_events")
        op.drop_index("ix_resource_request_events_resource_type", table_name="resource_request_events")
        op.drop_index("ix_resource_request_events_id", table_name="resource_request_events")
        op.drop_table("resource_request_events")

    if "hospitals" in tables:
        hosp_cols = {c["name"] for c in insp.get_columns("hospitals")}
        with op.batch_alter_table("hospitals") as batch_op:
            if "supporting_info" in hosp_cols:
                batch_op.drop_column("supporting_info")
            if "representative_name" in hosp_cols:
                batch_op.drop_column("representative_name")

    if "ambulances" in tables:
        amb_cols = {c["name"] for c in insp.get_columns("ambulances")}
        with op.batch_alter_table("ambulances") as batch_op:
            if "registered_by_user_id" in amb_cols:
                batch_op.drop_index("ix_ambulances_registered_by_user_id")
                batch_op.drop_column("registered_by_user_id")
            if "supporting_info" in amb_cols:
                batch_op.drop_column("supporting_info")
            if "contact_details" in amb_cols:
                batch_op.drop_column("contact_details")
            if "base_location" in amb_cols:
                batch_op.drop_column("base_location")
