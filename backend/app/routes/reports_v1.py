from datetime import datetime
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.routes.auth import require_roles
from app.services.rate_limiter import rate_limit_dependency
from app.services.report_export_service import ReportExportService
from app.utils.datetime_utils import utc_now

router = APIRouter(prefix="/reports", tags=["Operational Reports Export v1"])


@router.get("/export")
def export_operational_report(
    report_type: Literal["audits", "incidents", "summary"] = Query("audits"),
    export_format: Literal["csv", "pdf"] = Query("csv", alias="format"),
    action: Optional[str] = Query(None),
    entity_type: Optional[str] = Query(None),
    entity_id: Optional[str] = Query(None),
    actor_role: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    category: Optional[str] = Query(None),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="report_export",
            limit_attr="RATE_LIMIT_EXPORT_MAX",
            window_attr="RATE_LIMIT_EXPORT_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Export audit logs, incident summaries, or analytics KPI reports as CSV or PDF (Administrator only).
    Applies filter parameters identically, injects report metadata headers, and redacts sensitive PII.
    """
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date cannot be later than end_date.",
        )

    filters = {
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "actor_role": actor_role,
        "search": search,
        "status": status_filter,
        "category": category,
        "start_date": start_date,
        "end_date": end_date,
    }

    timestamp_slug = utc_now().strftime("%Y%m%d_%H%M%S")
    filename = f"sern_{report_type}_{timestamp_slug}.{export_format}"

    if export_format == "csv":
        content = ReportExportService.generate_csv(
            db,
            report_type=report_type,
            actor=_auth,
            filters=filters,
        )
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    content = ReportExportService.generate_pdf(
        db,
        report_type=report_type,
        actor=_auth,
        filters=filters,
    )
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
