import logging
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.config import settings
from app.database.connection import get_db
from app.services.ml_service import ml_service

logger = logging.getLogger("sern.health")
router = APIRouter(prefix="/health", tags=["Health"])


@router.get("")
def check_health(db: Session = Depends(get_db)):
    """Health check endpoint verifying database connectivity and ML predictor status."""
    db_status = "connected"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("Health check database probe failed: %s", exc)
        db_status = f"error: {str(exc)}" if settings.DEBUG else "unavailable"

    return {
        "status": "healthy" if db_status == "connected" else "degraded",
        "service": "SERN Backend MVP",
        "database": db_status,
        "ml_model_loaded": ml_service.is_available
    }

