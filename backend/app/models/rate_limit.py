from datetime import datetime
from sqlalchemy import Column, DateTime, Index, Integer, String, UniqueConstraint
from app.database.base import Base
from app.utils.datetime_utils import utc_now


class RateLimitEntry(Base):
    """Shared fixed-window rate-limit counter table supporting multi-worker deployments."""

    __tablename__ = "rate_limit_entries"

    id = Column(Integer, primary_key=True, index=True)
    bucket_key = Column(String(255), nullable=False)
    window_start = Column(Integer, nullable=False)
    hit_count = Column(Integer, nullable=False, default=1)
    expires_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("bucket_key", "window_start", name="uq_rate_limit_bucket_window"),
        Index("ix_rate_limit_expires_at", "expires_at"),
    )
