from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database.base import Base
from app.utils.datetime_utils import utc_now


class Ambulance(Base):
    __tablename__ = "ambulances"

    id = Column(Integer, primary_key=True, index=True)
    registration_number = Column(String(100), unique=True, index=True, nullable=False)
    ambulance_code = Column(String(60), unique=True, index=True, nullable=True)
    vehicle_type = Column(String(50), nullable=False, default="ALS")
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)

    # Operational states: AVAILABLE, ON_HOLD, ASSIGNED, EN_ROUTE, AT_SCENE,
    # TRANSPORTING, AT_HOSPITAL, OUT_OF_SERVICE (plus legacy UNAVAILABLE)
    status = Column(String(50), default="AVAILABLE", nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    assigned_staff_user_id = Column(
        Integer,
        ForeignKey("users.id", use_alter=True, name="fk_ambulances_assigned_staff_user"),
        nullable=True,
    )
    approval_status = Column(String(30), nullable=False, default="APPROVED", index=True)
    approval_notes = Column(Text, nullable=True)
    base_location = Column(String(255), nullable=True)
    contact_details = Column(String(255), nullable=True)
    supporting_info = Column(Text, nullable=True)
    registered_by_user_id = Column(
        Integer,
        ForeignKey("users.id", use_alter=True, name="fk_ambulances_registered_by_user"),
        nullable=True,
        index=True,
    )
    last_location_at = Column(DateTime, nullable=True)

    last_updated = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)

    # Relationships
    assignments = relationship("Assignment", back_populates="ambulance", cascade="all, delete-orphan")
    emergencies = relationship("Emergency", back_populates="assigned_ambulance")
