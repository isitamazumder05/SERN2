from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.notification import Notification
from app.routes.auth import require_roles
from app.schemas.notification import NotificationResponse
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/notifications", tags=["Scoped Notifications v1"])


@router.get("")
def list_scoped_notifications(
    emergency_id: Optional[int] = Query(None, ge=1),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen", "Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """
    List notifications strictly scoped to the authenticated user's role and ownership:
    - Public Citizen: notifications sent to their email or tied to their own reported incidents.
    - Ambulance Staff: notifications sent to their email, unit code/registration, or assigned emergencies.
    - Hospital Staff: notifications for their own hospital.
    - Administrator: full operational notifications stream.
    """
    query, allowed = NotificationService.build_scoped_query(db, _auth)
    if not allowed or query is None:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}

    if emergency_id is not None:
        query = query.filter(Notification.emergency_id == emergency_id)

    total = query.count()
    rows = query.order_by(Notification.timestamp.desc(), Notification.id.desc()).offset(offset).limit(limit).all()
    return {
        "items": [NotificationResponse.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
