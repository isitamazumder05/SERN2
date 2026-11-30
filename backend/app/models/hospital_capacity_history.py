from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from app.database.base import Base
from app.utils.datetime_utils import utc_now


class HospitalCapacityHistory(Base):
    __tablename__ = "hospital_capacity_history"

    id = Column(Integer, primary_key=True, index=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id"), nullable=False, index=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    general_beds_total = Column(Integer, nullable=False, default=0)
    general_beds_available = Column(Integer, nullable=False, default=0)
    icu_beds_total = Column(Integer, nullable=False, default=0)
    icu_beds_available = Column(Integer, nullable=False, default=0)
    trauma_capacity_total = Column(Integer, nullable=False, default=0)
    trauma_capacity_available = Column(Integer, nullable=False, default=0)
    availability_status = Column(String(30), nullable=False, default="OPEN")
    note = Column(Text, nullable=True)
    recorded_at = Column(DateTime, nullable=False, default=utc_now)
