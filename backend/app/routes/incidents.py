from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.models.incident import IncidentMedia
from app.routes.auth import require_roles
from app.schemas.accident import SensorDataInput
from app.schemas.assignment import V1AssignmentResponse, V1IncidentAssignRequest
from app.schemas.incident import (
    IncidentCreateRequest,
    IncidentDispatchApproveRequest,
    IncidentListResponse,
    IncidentMoreInfoSubmitRequest,
    IncidentRejectRequest,
    IncidentRequestInfoRequest,
    IncidentResponse,
    IncidentVerifyRequest,
)
from app.services.incident_service import (
    IncidentConflictError,
    IncidentNotFoundError,
    IncidentPermissionError,
    IncidentService,
)
from app.services.assignment_service import (
    AssignmentConflictError,
    AssignmentNotFoundError,
    AssignmentPermissionError,
    AssignmentService,
)
from app.services.ml_service import MLServiceError, ml_service
from app.services.rate_limiter import rate_limit_dependency
from app.services.upload_service import (
    MAX_ATTACHMENTS_PER_INCIDENT,
    UploadService,
    UploadValidationError,
)

router = APIRouter(prefix="/incidents", tags=["Incidents & Verification"])


def _handle_domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (IncidentNotFoundError, AssignmentNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (IncidentPermissionError, AssignmentPermissionError)):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, (IncidentConflictError, AssignmentConflictError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, UploadValidationError):
        return HTTPException(status_code=exc.status_code, detail=str(exc))
    if isinstance(exc, MLServiceError):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


async def _read_upload_items(files: List[UploadFile]) -> List[dict]:
    if len(files) > MAX_ATTACHMENTS_PER_INCIDENT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At most {MAX_ATTACHMENTS_PER_INCIDENT} image attachments may be uploaded at once.",
        )
    items = []
    for upload in files:
        if not upload or not upload.filename:
            continue
        data = await upload.read(settings.MAX_UPLOAD_BYTES + 1)
        if len(data) > settings.MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Uploaded image '{upload.filename}' exceeds max size ({settings.MAX_UPLOAD_BYTES} bytes).",
            )
        items.append({
            "filename": upload.filename,
            "content_type": upload.content_type or "",
            "data": data,
        })
    return items


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
async def submit_citizen_incident(
    request: Request,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="incident_submit",
            limit_attr="RATE_LIMIT_INCIDENT_SUBMIT_MAX",
            window_attr="RATE_LIMIT_INCIDENT_SUBMIT_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Submit a citizen emergency report (Public Citizen only).
    Supports application/json or multipart/form-data with optional supporting image uploads.
    """
    content_type = (request.headers.get("content-type") or "").lower()
    attachments: List[dict] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_fields = {
            "category": form.get("category"),
            "severity": form.get("severity"),
            "description": form.get("description"),
            "latitude": form.get("latitude"),
            "longitude": form.get("longitude"),
            "address_label": form.get("address_label") or None,
            "incident_timestamp": form.get("incident_timestamp") or None,
        }
        try:
            payload = IncidentCreateRequest(**raw_fields)
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=jsonable_encoder(exc.errors()))

        upload_files = [
            value
            for value in form.getlist("files")
            if hasattr(value, "read") and getattr(value, "filename", None)
        ]
        if not upload_files and hasattr(form.get("file"), "read"):
            single = form.get("file")
            if getattr(single, "filename", None):
                upload_files = [single]
        attachments = await _read_upload_items(upload_files)
    else:
        try:
            raw_json = await request.json()
            payload = IncidentCreateRequest(**raw_json)
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=jsonable_encoder(exc.errors()))
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON payload: {exc}")

    try:
        incident = IncidentService.create_citizen_incident(
            db,
            payload=payload,
            actor=_auth,
            attachments=attachments,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.get("", response_model=IncidentListResponse)
def list_incidents(
    status_filter: Optional[str] = Query(None, alias="status"),
    source: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen", "Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """
    Role-scoped incident query:
    - Public Citizen: own reported incidents only.
    - Administrator: full review queue with status/source/category/severity/search filters.
    - Ambulance Staff: incidents assigned to their ambulance unit.
    - Hospital Staff: incidents routed to their hospital.
    """
    try:
        rows, total = IncidentService.list_incidents(
            db,
            actor=_auth,
            status_filter=status_filter,
            source_filter=source,
            category_filter=category,
            severity_filter=severity,
            search=search,
            limit=limit,
            offset=offset,
        )
        return IncidentListResponse(
            items=[IncidentService.serialize_incident(db, row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.get("/{incident_id}", response_model=IncidentResponse)
def get_incident_detail(
    incident_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen", "Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Retrieve a single incident subject to role and resource ownership rules."""
    try:
        incident = IncidentService.get_incident_by_id(db, incident_id)
        IncidentService.assert_incident_read_access(db, incident, _auth)
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/media", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
async def upload_incident_media(
    incident_id: int,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen", "Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="incident_upload",
            limit_attr="RATE_LIMIT_UPLOAD_MAX",
            window_attr="RATE_LIMIT_UPLOAD_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """Upload validated image evidence for an incident (owning citizen or administrator)."""
    attachments = await _read_upload_items(files)
    if not attachments:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one valid image file is required.",
        )
    try:
        incident = IncidentService.attach_media(
            db,
            incident_id=incident_id,
            actor=_auth,
            attachments=attachments,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.get("/{incident_id}/media/{media_id}")
def download_incident_media(
    incident_id: int,
    media_id: int,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen", "Administrator", "Ambulance Staff", "Hospital Staff")),
):
    """Download an incident image attachment subject to ownership authorization and safe path checks."""
    try:
        incident = IncidentService.get_incident_by_id(db, incident_id)
        IncidentService.assert_incident_read_access(db, incident, _auth)
        media = (
            db.query(IncidentMedia)
            .filter(IncidentMedia.id == media_id, IncidentMedia.incident_id == incident.id)
            .first()
        )
        if not media:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media attachment not found.")
        if UploadService.is_supabase_storage():
            media_bytes = UploadService.read_media_bytes(media.storage_path)
            if media_bytes is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored media file is missing.")
            return Response(
                content=media_bytes,
                media_type=media.content_type,
                headers={
                    "Content-Disposition": f'inline; filename="{media.filename}"',
                    "X-Content-Type-Options": "nosniff",
                },
            )
        safe_path = UploadService.resolve_safe_media_path(media.storage_path)
        if not safe_path.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored media file is missing.")
        return FileResponse(
            path=str(safe_path),
            media_type=media.content_type,
            filename=media.filename,
            headers={
                "Content-Disposition": f'inline; filename="{media.filename}"',
                "X-Content-Type-Options": "nosniff",
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/more-info", response_model=IncidentResponse)
async def submit_more_info_response(
    incident_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Public Citizen")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="incident_upload",
            limit_attr="RATE_LIMIT_UPLOAD_MAX",
            window_attr="RATE_LIMIT_UPLOAD_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """Citizen submits follow-up details (and optional image evidence) for MORE_INFO_REQUESTED."""
    content_type = (request.headers.get("content-type") or "").lower()
    attachments: List[dict] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_fields = {
            "response_text": form.get("response_text"),
            "address_label": form.get("address_label") or None,
            "severity": form.get("severity") or None,
        }
        try:
            payload = IncidentMoreInfoSubmitRequest(**raw_fields)
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=jsonable_encoder(exc.errors()))

        upload_files = [
            value
            for value in form.getlist("files")
            if hasattr(value, "read") and getattr(value, "filename", None)
        ]
        attachments = await _read_upload_items(upload_files)
    else:
        try:
            raw_json = await request.json()
            payload = IncidentMoreInfoSubmitRequest(**raw_json)
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=jsonable_encoder(exc.errors()))
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON payload: {exc}")

    try:
        incident = IncidentService.submit_more_info(
            db,
            incident_id=incident_id,
            payload=payload,
            actor=_auth,
            attachments=attachments,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/verify", response_model=IncidentResponse)
def verify_incident(
    incident_id: int,
    payload: IncidentVerifyRequest = IncidentVerifyRequest(),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Administrator verification step (does NOT approve dispatch automatically)."""
    try:
        incident = IncidentService.admin_verify(
            db,
            incident_id=incident_id,
            payload=payload,
            actor=_auth,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/reject", response_model=IncidentResponse)
def reject_incident(
    incident_id: int,
    payload: IncidentRejectRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Administrator rejection step with mandatory audit reason."""
    try:
        incident = IncidentService.admin_reject(
            db,
            incident_id=incident_id,
            payload=payload,
            actor=_auth,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/request-info", response_model=IncidentResponse)
def request_more_info_for_incident(
    incident_id: int,
    payload: IncidentRequestInfoRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """Administrator requests clarification or evidence from the reporting citizen."""
    try:
        incident = IncidentService.admin_request_more_info(
            db,
            incident_id=incident_id,
            payload=payload,
            actor=_auth,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/approve-dispatch", response_model=IncidentResponse)
def approve_incident_dispatch(
    incident_id: int,
    payload: IncidentDispatchApproveRequest = IncidentDispatchApproveRequest(),
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Separate explicit Administrator dispatch approval for a VERIFIED incident.
    Creates an operational Emergency (PENDING) without modifying verification or ML boundaries.
    """
    try:
        incident = IncidentService.admin_approve_dispatch(
            db,
            incident_id=incident_id,
            payload=payload,
            actor=_auth,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/ml-advisory", response_model=IncidentResponse)
def run_incident_ml_advisory(
    incident_id: int,
    payload: SensorDataInput,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Run AccidentDetectionML strictly as advisory decision support on valid vehicle sensor inputs
    for an existing incident. Never verifies, rejects, or dispatches automatically.
    """
    sensor_dict = {
        "gsensor": payload.gsensor,
        "gyro": payload.gyro,
        "gps_speed": payload.gps_speed,
        "vehiclesize": payload.vehiclesize,
        "gyro_is_hd": payload.gyro_is_hd,
    }
    try:
        incident = IncidentService.attach_ml_advisory_to_incident(
            db,
            incident_id=incident_id,
            sensor_dict=sensor_dict,
            actor=_auth,
            ml_svc=ml_service,
        )
        return IncidentService.serialize_incident(db, incident)
    except Exception as exc:
        raise _handle_domain_error(exc)


@router.post("/{incident_id}/assign", response_model=V1AssignmentResponse)
def assign_unit_to_incident(
    incident_id: int,
    payload: V1IncidentAssignRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator")),
):
    """
    Assign an approved, available ambulance and optional destination hospital to a
    DISPATCH_APPROVED incident (Administrator only).
    """
    try:
        return AssignmentService.assign_unit(
            db,
            incident_id=incident_id,
            ambulance_id=payload.ambulance_id,
            hospital_id=payload.hospital_id,
            notes=payload.notes,
            actor=_auth,
        )
    except Exception as exc:
        raise _handle_domain_error(exc)
