from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import relationship

from app.database.base import Base
from app.utils.datetime_utils import utc_now


class Hospital(Base):
    __tablename__ = "hospitals"

    id = Column(Integer, primary_key=True, index=True)
    hospital_code = Column(String(60), unique=True, index=True, nullable=True)
    name = Column(String(255), nullable=False, index=True)
    address = Column(String(500), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    contact_information = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    facilities = Column(JSON, nullable=False, default=lambda: ["EMERGENCY", "TRAUMA", "ICU"])
    general_beds_total = Column(Integer, nullable=False, default=0)
    general_beds_available = Column(Integer, nullable=False, default=0)
    icu_beds_total = Column(Integer, nullable=False, default=0)
    icu_beds_available = Column(Integer, nullable=False, default=0)
    trauma_capacity_total = Column(Integer, nullable=False, default=0)
    trauma_capacity_available = Column(Integer, nullable=False, default=0)
    availability_status = Column(String(30), nullable=False, default="UNKNOWN")
    capacity_updated_at = Column(DateTime, nullable=True)
    approval_status = Column(String(30), nullable=False, default="APPROVED", index=True)
    approval_notes = Column(Text, nullable=True)
    representative_name = Column(String(150), nullable=True)
    supporting_info = Column(Text, nullable=True)
    registered_by_user_id = Column(
        Integer,
        ForeignKey("users.id", use_alter=True, name="fk_hospitals_registered_by_user"),
        nullable=True,
    )

    created_at = Column(DateTime, default=utc_now, nullable=False)

    # Relationships
    emergencies = relationship("Emergency", back_populates="hospital")
