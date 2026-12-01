"""Phase 2 core schema extensions and operational tables.

Revision ID: 0002_phase2_core_schema
Revises: 0001_phase1_baseline
Create Date: 2026-11-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_phase2_core_schema"
down_revision: Union[str, None] = "0001_phase1_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SEEDED_HOSPITAL_CODES = {
    "SPARSH Hospital RR Nagar": "HOSP-BLR-01",
    "Victoria Hospital & Trauma Care": "HOSP-BLR-02",
    "Apollo Hospitals Bannerghatta": "HOSP-BLR-03",
    "Manipal Hospital Whitefield": "HOSP-BLR-04",
    "Bowring & Lady Curzon Hospital": "HOSP-BLR-05",
    "Fortis Hospital Cunningham": "HOSP-BLR-06",
}


def _existing_cols(insp, table_name: str) -> set[str]:
    return {col["name"] for col in insp.get_columns(table_name)}


def _existing_indexes(insp, table_name: str) -> set[str]:
    return {idx["name"] for idx in insp.get_indexes(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1. Extend users table
    user_cols = _existing_cols(insp, "users")
    with op.batch_alter_table("users") as batch_op:
        if "is_active" not in user_cols:
            batch_op.add_column(sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
        if "ambulance_id" not in user_cols:
            batch_op.add_column(sa.Column("ambulance_id", sa.Integer(), nullable=True))
        if "hospital_id" not in user_cols:
            batch_op.add_column(sa.Column("hospital_id", sa.Integer(), nullable=True))
        if "updated_at" not in user_cols:
            batch_op.add_column(sa.Column("updated_at", sa.DateTime(), nullable=True))

    # 2. Extend ambulances table
    amb_cols = _existing_cols(insp, "ambulances")
    amb_idx = _existing_indexes(insp, "ambulances")
    with op.batch_alter_table("ambulances") as batch_op:
        if "ambulance_code" not in amb_cols:
            batch_op.add_column(sa.Column("ambulance_code", sa.String(length=60), nullable=True))
        if "vehicle_type" not in amb_cols:
            batch_op.add_column(sa.Column("vehicle_type", sa.String(length=50), nullable=False, server_default="ALS"))
        if "assigned_staff_user_id" not in amb_cols:
            batch_op.add_column(sa.Column("assigned_staff_user_id", sa.Integer(), nullable=True))
        if "approval_status" not in amb_cols:
            batch_op.add_column(sa.Column("approval_status", sa.String(length=30), nullable=False, server_default="APPROVED"))
        if "approval_notes" not in amb_cols:
            batch_op.add_column(sa.Column("approval_notes", sa.Text(), nullable=True))
        if "last_location_at" not in amb_cols:
            batch_op.add_column(sa.Column("last_location_at", sa.DateTime(), nullable=True))

    if "ix_ambulances_ambulance_code" not in amb_idx:
        op.create_index("ix_ambulances_ambulance_code", "ambulances", ["ambulance_code"], unique=True)
    if "ix_ambulances_approval_status" not in amb_idx:
        op.create_index("ix_ambulances_approval_status", "ambulances", ["approval_status"], unique=False)

    # 3. Extend hospitals table
    hosp_cols = _existing_cols(insp, "hospitals")
    hosp_idx = _existing_indexes(insp, "hospitals")
    with op.batch_alter_table("hospitals") as batch_op:
        if "hospital_code" not in hosp_cols:
            batch_op.add_column(sa.Column("hospital_code", sa.String(length=60), nullable=True))
        if "facilities" not in hosp_cols:
            batch_op.add_column(sa.Column("facilities", sa.JSON(), nullable=False, server_default="[]"))
        if "general_beds_total" not in hosp_cols:
            batch_op.add_column(sa.Column("general_beds_total", sa.Integer(), nullable=False, server_default="0"))
        if "general_beds_available" not in hosp_cols:
            batch_op.add_column(sa.Column("general_beds_available", sa.Integer(), nullable=False, server_default="0"))
        if "icu_beds_total" not in hosp_cols:
            batch_op.add_column(sa.Column("icu_beds_total", sa.Integer(), nullable=False, server_default="0"))
        if "icu_beds_available" not in hosp_cols:
            batch_op.add_column(sa.Column("icu_beds_available", sa.Integer(), nullable=False, server_default="0"))
        if "trauma_capacity_total" not in hosp_cols:
            batch_op.add_column(sa.Column("trauma_capacity_total", sa.Integer(), nullable=False, server_default="0"))
        if "trauma_capacity_available" not in hosp_cols:
            batch_op.add_column(sa.Column("trauma_capacity_available", sa.Integer(), nullable=False, server_default="0"))
        if "availability_status" not in hosp_cols:
            batch_op.add_column(sa.Column("availability_status", sa.String(length=30), nullable=False, server_default="UNKNOWN"))
        if "capacity_updated_at" not in hosp_cols:
            batch_op.add_column(sa.Column("capacity_updated_at", sa.DateTime(), nullable=True))
        if "approval_status" not in hosp_cols:
            batch_op.add_column(sa.Column("approval_status", sa.String(length=30), nullable=False, server_default="APPROVED"))
        if "approval_notes" not in hosp_cols:
            batch_op.add_column(sa.Column("approval_notes", sa.Text(), nullable=True))
        if "registered_by_user_id" not in hosp_cols:
            batch_op.add_column(sa.Column("registered_by_user_id", sa.Integer(), nullable=True))

    if "ix_hospitals_hospital_code" not in hosp_idx:
        op.create_index("ix_hospitals_hospital_code", "hospitals", ["hospital_code"], unique=True)
    if "ix_hospitals_approval_status" not in hosp_idx:
        op.create_index("ix_hospitals_approval_status", "hospitals", ["approval_status"], unique=False)

    # 4. Create new operational tables if absent
    if not insp.has_table("incidents"):
        op.create_table(
            "incidents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("reference_code", sa.String(length=40), nullable=False),
            sa.Column("source", sa.String(length=40), nullable=False),
            sa.Column("category", sa.String(length=50), nullable=False),
            sa.Column("severity", sa.String(length=30), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("incident_timestamp", sa.DateTime(), nullable=False),
            sa.Column("latitude", sa.Float(), nullable=False),
            sa.Column("longitude", sa.Float(), nullable=False),
            sa.Column("address_label", sa.String(length=255), nullable=True),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("reporter_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("ml_accident_id", sa.Integer(), sa.ForeignKey("accidents.id"), nullable=True, unique=True),
            sa.Column("emergency_id", sa.Integer(), sa.ForeignKey("emergencies.id"), nullable=True, unique=True),
            sa.Column("verification_reason", sa.Text(), nullable=True),
            sa.Column("more_info_prompt", sa.Text(), nullable=True),
            sa.Column("reporter_follow_up", sa.Text(), nullable=True),
            sa.Column("verified_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("verified_at", sa.DateTime(), nullable=True),
            sa.Column("dispatch_approved_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("dispatch_approved_at", sa.DateTime(), nullable=True),
            sa.Column("resolved_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_incidents_reference_code", "incidents", ["reference_code"], unique=True)
        op.create_index("ix_incidents_status", "incidents", ["status"], unique=False)
        op.create_index("ix_incidents_reporter_user_id", "incidents", ["reporter_user_id"], unique=False)

    if not insp.has_table("incident_media"):
        op.create_table(
            "incident_media",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id"), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("content_type", sa.String(length=100), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("storage_path", sa.String(length=500), nullable=False),
            sa.Column("uploaded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_incident_media_incident_id", "incident_media", ["incident_id"], unique=False)

    if not insp.has_table("incident_events"):
        op.create_table(
            "incident_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id"), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("actor_role", sa.String(length=50), nullable=True),
            sa.Column("from_status", sa.String(length=40), nullable=True),
            sa.Column("to_status", sa.String(length=40), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id"], unique=False)

    if not insp.has_table("hospital_capacity_history"):
        op.create_table(
            "hospital_capacity_history",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
            sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("general_beds_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("general_beds_available", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("icu_beds_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("icu_beds_available", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("trauma_capacity_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("trauma_capacity_available", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("availability_status", sa.String(length=30), nullable=False, server_default="OPEN"),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("recorded_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_hospital_capacity_history_hospital_id", "hospital_capacity_history", ["hospital_id"], unique=False)

    if not insp.has_table("audit_logs"):
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("actor_id", sa.String(length=80), nullable=True),
            sa.Column("actor_email", sa.String(length=255), nullable=True),
            sa.Column("actor_role", sa.String(length=50), nullable=True),
            sa.Column("action", sa.String(length=100), nullable=False),
            sa.Column("entity_type", sa.String(length=60), nullable=False),
            sa.Column("entity_id", sa.String(length=80), nullable=False),
            sa.Column("before_state", sa.JSON(), nullable=True),
            sa.Column("after_state", sa.JSON(), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_audit_logs_action", "audit_logs", ["action"], unique=False)
        op.create_index("ix_audit_logs_entity_type", "audit_logs", ["entity_type"], unique=False)
        op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"], unique=False)
        op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"], unique=False)

    # 5. Backfill stable codes & defaults for existing records without altering core data
    hosp_rows = bind.execute(sa.text("SELECT id, name, hospital_code FROM hospitals ORDER BY id ASC")).fetchall()
    used_codes = {row[2] for row in hosp_rows if row[2]}
    for hosp_id, hosp_name, existing_code in hosp_rows:
        if existing_code:
            continue
        candidate = SEEDED_HOSPITAL_CODES.get(hosp_name)
        if not candidate or candidate in used_codes:
            candidate = f"HOSP-LEGACY-{hosp_id:03d}"
        used_codes.add(candidate)
        bind.execute(
            sa.text("UPDATE hospitals SET hospital_code = :code, facilities = :fac WHERE id = :hid").bindparams(
                sa.bindparam("fac", type_=sa.JSON())
            ),
            {"code": candidate, "fac": ["EMERGENCY", "TRAUMA", "ICU"], "hid": hosp_id},
        )

    amb_rows = bind.execute(sa.text("SELECT id, ambulance_code FROM ambulances ORDER BY id ASC")).fetchall()
    for amb_id, existing_code in amb_rows:
        if not existing_code:
            bind.execute(
                sa.text("UPDATE ambulances SET ambulance_code = :code WHERE id = :aid"),
                {"code": f"AMB-{amb_id:03d}", "aid": amb_id},
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    for table in ("audit_logs", "hospital_capacity_history", "incident_events", "incident_media", "incidents"):
        if insp.has_table(table):
            op.drop_table(table)

    hosp_cols = _existing_cols(insp, "hospitals")
    hosp_idx = _existing_indexes(insp, "hospitals")
    if "ix_hospitals_hospital_code" in hosp_idx:
        op.drop_index("ix_hospitals_hospital_code", table_name="hospitals")
    if "ix_hospitals_approval_status" in hosp_idx:
        op.drop_index("ix_hospitals_approval_status", table_name="hospitals")
    with op.batch_alter_table("hospitals") as batch_op:
        for col in (
            "registered_by_user_id",
            "approval_notes",
            "approval_status",
            "capacity_updated_at",
            "availability_status",
            "trauma_capacity_available",
            "trauma_capacity_total",
            "icu_beds_available",
            "icu_beds_total",
            "general_beds_available",
            "general_beds_total",
            "facilities",
            "hospital_code",
        ):
            if col in hosp_cols:
                batch_op.drop_column(col)

    amb_cols = _existing_cols(insp, "ambulances")
    amb_idx = _existing_indexes(insp, "ambulances")
    if "ix_ambulances_ambulance_code" in amb_idx:
        op.drop_index("ix_ambulances_ambulance_code", table_name="ambulances")
    if "ix_ambulances_approval_status" in amb_idx:
        op.drop_index("ix_ambulances_approval_status", table_name="ambulances")
    with op.batch_alter_table("ambulances") as batch_op:
        for col in (
            "last_location_at",
            "approval_notes",
            "approval_status",
            "assigned_staff_user_id",
            "vehicle_type",
            "ambulance_code",
        ):
            if col in amb_cols:
                batch_op.drop_column(col)

    user_cols = _existing_cols(insp, "users")
    with op.batch_alter_table("users") as batch_op:
        for col in ("updated_at", "hospital_id", "ambulance_id", "is_active"):
            if col in user_cols:
                batch_op.drop_column(col)
