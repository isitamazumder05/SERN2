"""Phase 1 baseline schema.

Revision ID: 0001_phase1_baseline
Revises:
Create Date: 2026-11-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_phase1_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=50), nullable=False),
            sa.Column("credential_id", sa.String(length=100), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_users_id", "users", ["id"], unique=False)
        op.create_index("ix_users_email", "users", ["email"], unique=True)

    if not insp.has_table("accidents"):
        op.create_table(
            "accidents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("latitude", sa.Float(), nullable=False),
            sa.Column("longitude", sa.Float(), nullable=False),
            sa.Column("timestamp", sa.DateTime(), nullable=False),
            sa.Column("sensor_data", sa.JSON(), nullable=False),
            sa.Column("vehicle_size", sa.String(length=50), nullable=True),
            sa.Column("gyro_is_hd", sa.Boolean(), nullable=False),
            sa.Column("accident_prediction", sa.Boolean(), nullable=False),
            sa.Column("accident_probability", sa.Float(), nullable=False),
            sa.Column("model_threshold", sa.Float(), nullable=False),
            sa.Column("validation_status", sa.String(length=50), nullable=False),
            sa.Column("validation_notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not insp.has_table("ambulances"):
        op.create_table(
            "ambulances",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("registration_number", sa.String(length=100), nullable=False, unique=True),
            sa.Column("latitude", sa.Float(), nullable=False),
            sa.Column("longitude", sa.Float(), nullable=False),
            sa.Column("status", sa.String(length=50), nullable=False),
            sa.Column("last_updated", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not insp.has_table("hospitals"):
        op.create_table(
            "hospitals",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("address", sa.String(length=500), nullable=False),
            sa.Column("latitude", sa.Float(), nullable=False),
            sa.Column("longitude", sa.Float(), nullable=False),
            sa.Column("contact_information", sa.String(length=255), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not insp.has_table("emergencies"):
        op.create_table(
            "emergencies",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("accident_id", sa.Integer(), sa.ForeignKey("accidents.id"), nullable=False, unique=True),
            sa.Column("assigned_ambulance_id", sa.Integer(), sa.ForeignKey("ambulances.id"), nullable=True),
            sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=True),
            sa.Column("status", sa.String(length=50), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("completion_timestamp", sa.DateTime(), nullable=True),
        )

    if not insp.has_table("assignments"):
        op.create_table(
            "assignments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_id", sa.Integer(), sa.ForeignKey("emergencies.id"), nullable=False),
            sa.Column("ambulance_id", sa.Integer(), sa.ForeignKey("ambulances.id"), nullable=False),
            sa.Column("assignment_timestamp", sa.DateTime(), nullable=False),
            sa.Column("status", sa.String(length=50), nullable=False),
        )

    if not insp.has_table("notifications"):
        op.create_table(
            "notifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_id", sa.Integer(), sa.ForeignKey("emergencies.id"), nullable=True),
            sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=True),
            sa.Column("recipient", sa.String(length=255), nullable=False),
            sa.Column("notification_type", sa.String(length=100), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("delivery_status", sa.String(length=50), nullable=False),
            sa.Column("is_simulated", sa.Boolean(), nullable=False),
            sa.Column("timestamp", sa.DateTime(), nullable=False),
        )

    if not insp.has_table("route_info"):
        op.create_table(
            "route_info",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("emergency_id", sa.Integer(), sa.ForeignKey("emergencies.id"), nullable=False, unique=True),
            sa.Column("distance_km", sa.Float(), nullable=False),
            sa.Column("estimated_duration_minutes", sa.Float(), nullable=False),
            sa.Column("route_geometry", sa.JSON(), nullable=True),
            sa.Column("source", sa.String(length=100), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for table in ("route_info", "notifications", "assignments", "emergencies", "hospitals", "ambulances", "accidents", "users"):
        if insp.has_table(table):
            op.drop_table(table)
