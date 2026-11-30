from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["Operational Analytics v1"])


@router.get("/summary")
def get_analytics_summary(
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Return real SQL-backed emergency operations KPIs, response SLA metrics, fleet readiness,
    and hospital capacity metrics (Administrator only).
    """
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date cannot be later than end_date.",
        )
    return AnalyticsService.compute_summary(
        db,
        start_date=start_date,
        end_date=end_date,
    )
