from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from app.database.connection import get_db
from app.models.notification import Notification
from app.schemas.notification import (
    NotificationCreate,
    NotificationResponse,
)
from app.services.notification_service import NotificationService
from app.routes.auth import require_roles

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.post("", response_model=NotificationResponse, status_code=status.HTTP_201_CREATED)
def create_notification(
    payload: NotificationCreate,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Record an operational notification event (Administrator only).
    NOTE: Simulated fallback applies when external SMS/push credentials are omitted.
    """
    notification = NotificationService.record_notification(
        db=db,
        recipient=payload.recipient,
        notification_type=payload.notification_type,
        message=payload.message,
        emergency_id=payload.emergency_id,
        hospital_id=payload.hospital_id
    )
    db.commit()
    db.refresh(notification)
    return notification


@router.get("", response_model=List[NotificationResponse])
def list_notifications(
    emergency_id: Optional[int] = Query(None, description="Filter by associated emergency"),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """List notification events strictly scoped to the authenticated user's role and ownership."""
    query, allowed = NotificationService.build_scoped_query(db, _auth)
    if not allowed or query is None:
        return []
    if emergency_id is not None:
        query = query.filter(Notification.emergency_id == emergency_id)
    return query.order_by(Notification.id.desc()).all()


@router.get("/{notification_id}", response_model=NotificationResponse)
def get_notification(
    notification_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve notification event details by ID subject to strict ownership scoping."""
    raw = db.query(Notification).filter(Notification.id == notification_id).first()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Notification with ID {notification_id} not found."
        )
    query, allowed = NotificationService.build_scoped_query(db, _auth)
    if not allowed or query is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You are not authorized to view this notification.",
        )
    scoped = query.filter(Notification.id == notification_id).first()
    if not scoped:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You are not authorized to view this notification.",
        )
    return scoped

