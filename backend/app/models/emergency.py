from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from app.database.base import Base
from app.utils.datetime_utils import utc_now


class Emergency(Base):
    __tablename__ = "emergencies"

    id = Column(Integer, primary_key=True, index=True)
    accident_id = Column(Integer, ForeignKey("accidents.id"), unique=True, nullable=True)
    assigned_ambulance_id = Column(Integer, ForeignKey("ambulances.id"), nullable=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id"), nullable=True)

    # Statuses: PENDING, DISPATCHED, EN_ROUTE, AT_SCENE, TRANSPORTING, COMPLETED, CANCELLED
    status = Column(String(50), default="PENDING", nullable=False, index=True)

    # Hospital acceptance & handover tracking: NOT_ASSIGNED, PENDING_ACCEPTANCE, ACCEPTED, REJECTED, HANDED_OVER
    hospital_acceptance_status = Column(String(30), default="NOT_ASSIGNED", nullable=False)
    hospital_acceptance_notes = Column(Text, nullable=True)
    hospital_responded_by_user_id = Column(
        Integer,
        ForeignKey("users.id", use_alter=True, name="fk_emergencies_hospital_responded_by"),
        nullable=True,
    )
    hospital_responded_at = Column(DateTime, nullable=True)
    handover_confirmed_by_user_id = Column(
        Integer,
        ForeignKey("users.id", use_alter=True, name="fk_emergencies_handover_confirmed_by"),
        nullable=True,
    )
    handover_at = Column(DateTime, nullable=True)
    handover_notes = Column(Text, nullable=True)

    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    completion_timestamp = Column(DateTime, nullable=True)

    # Relationships
    accident = relationship("Accident", back_populates="emergency")
    assigned_ambulance = relationship("Ambulance", back_populates="emergencies")
    hospital = relationship("Hospital", back_populates="emergencies")
    assignments = relationship("Assignment", back_populates="emergency", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="emergency", cascade="all, delete-orphan")
    route = relationship("RouteInfo", back_populates="emergency", uselist=False, cascade="all, delete-orphan")

