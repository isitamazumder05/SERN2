from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from app.database.base import Base
from app.utils.datetime_utils import utc_now


class HospitalStaffInvitation(Base):
    """Single-use, time-limited, hashed-token onboarding invitation for Hospital Staff."""

    __tablename__ = "hospital_staff_invitations"

    id = Column(Integer, primary_key=True, index=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id"), nullable=False, index=True)
    staff_name = Column(String(120), nullable=False)
    staff_email = Column(String(255), nullable=False, index=True)
    token_hash = Column(String(128), unique=True, nullable=False, index=True)
    status = Column(String(30), nullable=False, default="PENDING", index=True)
    expires_at = Column(DateTime, nullable=False)
    delivery_mode = Column(String(40), nullable=False, default="MANUAL_DEV_LINK")

    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    activated_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    activated_at = Column(DateTime, nullable=True)
    revoked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    revoke_reason = Column(Text, nullable=True)

    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
