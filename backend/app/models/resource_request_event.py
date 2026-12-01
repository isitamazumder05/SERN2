from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text

from app.database.base import Base
from app.utils.datetime_utils import utc_now


class ResourceRequestEvent(Base):
    """Audit/coordination timeline events for ambulance & hospital onboarding requests."""

    __tablename__ = "resource_request_events"

    id = Column(Integer, primary_key=True, index=True)
    resource_type = Column(String(30), nullable=False, index=True)  # AMBULANCE | HOSPITAL
    resource_id = Column(Integer, nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    actor_role = Column(String(50), nullable=False)
    from_status = Column(String(40), nullable=True)
    to_status = Column(String(40), nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_resource_events_type_id", "resource_type", "resource_id"),
    )
