from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database.base import Base
from app.utils.datetime_utils import utc_now


class Incident(Base):
    __tablename__ = "incidents"

    id = Column(Integer, primary_key=True, index=True)
    reference_code = Column(String(40), unique=True, index=True, nullable=False)
    source = Column(String(40), nullable=False, default="CITIZEN_REPORT")
    category = Column(String(50), nullable=False)
    severity = Column(String(30), nullable=False)
    description = Column(Text, nullable=False)
    incident_timestamp = Column(DateTime, nullable=False, default=utc_now)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    address_label = Column(String(255), nullable=True)
    status = Column(String(40), nullable=False, default="PENDING_VERIFICATION", index=True)

    reporter_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    ml_accident_id = Column(Integer, ForeignKey("accidents.id"), nullable=True, unique=True)
    emergency_id = Column(Integer, ForeignKey("emergencies.id"), nullable=True, unique=True)

    verification_reason = Column(Text, nullable=True)
    more_info_prompt = Column(Text, nullable=True)
    reporter_follow_up = Column(Text, nullable=True)
    verified_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    dispatch_approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    dispatch_approved_at = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    media = relationship(
        "IncidentMedia",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentMedia.id.asc()",
    )
    events = relationship(
        "IncidentEvent",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentEvent.id.asc()",
    )
    ml_accident = relationship("Accident", foreign_keys=[ml_accident_id])
    emergency = relationship("Emergency", foreign_keys=[emergency_id])


class IncidentMedia(Base):
    __tablename__ = "incident_media"

    id = Column(Integer, primary_key=True, index=True)
    incident_id = Column(Integer, ForeignKey("incidents.id"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    storage_path = Column(String(500), nullable=False)
    uploaded_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)

    incident = relationship("Incident", back_populates="media")


class IncidentEvent(Base):
    __tablename__ = "incident_events"

    id = Column(Integer, primary_key=True, index=True)
    incident_id = Column(Integer, ForeignKey("incidents.id"), nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    actor_role = Column(String(50), nullable=True)
    from_status = Column(String(40), nullable=True)
    to_status = Column(String(40), nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)

    incident = relationship("Incident", back_populates="events")
