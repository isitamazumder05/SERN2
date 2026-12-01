from datetime import datetime, timedelta, timezone
import math
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.accident import SensorDataInput

INCIDENT_CATEGORIES = {
    "ROAD_CRASH",
    "MEDICAL_EMERGENCY",
    "FIRE_TRAUMA",
    "MULTI_VEHICLE",
    "PEDESTRIAN",
    "OTHER",
}

INCIDENT_SEVERITIES = {
    "LOW",
    "MODERATE",
    "HIGH",
    "CRITICAL",
}

INCIDENT_SOURCES = {
    "CITIZEN_REPORT",
    "ML_TELEMETRY",
    "ACCIDENT_SIMULATOR",
}

INCIDENT_STATUSES = {
    "REPORTED",
    "PENDING_VERIFICATION",
    "MORE_INFO_REQUESTED",
    "VERIFIED",
    "REJECTED",
    "DISPATCH_APPROVED",
    "AMBULANCE_ASSIGNED",
    "RESPONDING",
    "RESOLVED",
}


def _normalize_utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class IncidentCreateRequest(BaseModel):
    category: str = Field(..., description="Incident category")
    severity: str = Field(..., description="Initial reported severity")
    description: str = Field(..., min_length=5, max_length=2000)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    address_label: Optional[str] = Field(None, max_length=255)
    incident_timestamp: Optional[datetime] = None

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in INCIDENT_CATEGORIES:
            raise ValueError(f"Invalid category '{v}'. Allowed: {', '.join(sorted(INCIDENT_CATEGORIES))}")
        return val

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in INCIDENT_SEVERITIES:
            raise ValueError(f"Invalid severity '{v}'. Allowed: {', '.join(sorted(INCIDENT_SEVERITIES))}")
        return val

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 5:
            raise ValueError("Incident description must be at least 5 non-whitespace characters.")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coord(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("Coordinates must be finite numbers.")
        return v

    @field_validator("incident_timestamp")
    @classmethod
    def validate_timestamp(cls, v: Optional[datetime]) -> Optional[datetime]:
        norm = _normalize_utc_naive(v)
        if norm is not None:
            now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            if norm > now_naive + timedelta(minutes=15):
                raise ValueError("Incident timestamp cannot be significantly in the future.")
        return norm


class IncidentMoreInfoSubmitRequest(BaseModel):
    response_text: str = Field(..., min_length=3, max_length=2000)
    address_label: Optional[str] = Field(None, max_length=255)
    severity: Optional[str] = None

    @field_validator("response_text")
    @classmethod
    def validate_response_text(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 3:
            raise ValueError("Follow-up response must contain at least 3 characters.")
        return clean

    @field_validator("severity")
    @classmethod
    def validate_optional_severity(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        val = v.strip().upper()
        if val not in INCIDENT_SEVERITIES:
            raise ValueError(f"Invalid severity '{v}'.")
        return val


class IncidentVerifyRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)
    confirmed_severity: Optional[str] = None

    @field_validator("confirmed_severity")
    @classmethod
    def validate_confirmed_severity(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        val = v.strip().upper()
        if val not in INCIDENT_SEVERITIES:
            raise ValueError(f"Invalid severity '{v}'.")
        return val


class IncidentRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 3:
            raise ValueError("Rejection requires a clear reason (at least 3 characters).")
        return clean


class IncidentRequestInfoRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=1000)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 3:
            raise ValueError("Requesting more information requires a clear prompt (at least 3 characters).")
        return clean


class IncidentDispatchApproveRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)


class MLAdvisoryCreateRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    sensor_data: SensorDataInput
    address_label: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    source: str = Field(default="ACCIDENT_SIMULATOR")
    timestamp: Optional[datetime] = None

    @field_validator("source")
    @classmethod
    def validate_ml_source(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in {"ML_TELEMETRY", "ACCIDENT_SIMULATOR"}:
            raise ValueError("ML advisory source must be 'ML_TELEMETRY' or 'ACCIDENT_SIMULATOR'.")
        return val


class IncidentMediaResponse(BaseModel):
    id: int
    incident_id: int
    filename: str
    content_type: str
    file_size: int
    download_url: str
    created_at: datetime


class IncidentEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_id: int
    actor_user_id: Optional[int] = None
    actor_role: Optional[str] = None
    from_status: Optional[str] = None
    to_status: str
    note: Optional[str] = None
    created_at: datetime


class MLAdvisorySummary(BaseModel):
    accident_id: int
    accident_prediction: bool
    accident_probability: float
    model_threshold: float
    vehicle_size: Optional[str] = None
    gyro_is_hd: bool
    advisory_only: bool = True
    disclaimer: str = (
        "Binary crash detection advisory only; does not assess injury severity or replace administrator verification."
    )


class IncidentReporterSummary(BaseModel):
    id: int
    name: str
    email: str


class IncidentResponse(BaseModel):
    id: int
    reference_code: str
    source: str
    is_simulated: bool = False
    category: str
    severity: str
    description: str
    incident_timestamp: datetime
    latitude: float
    longitude: float
    address_label: Optional[str] = None
    status: str

    reporter_user_id: Optional[int] = None
    ml_accident_id: Optional[int] = None
    emergency_id: Optional[int] = None
    emergency_status: Optional[str] = None

    verification_reason: Optional[str] = None
    more_info_prompt: Optional[str] = None
    reporter_follow_up: Optional[str] = None
    verified_by_user_id: Optional[int] = None
    verified_at: Optional[datetime] = None
    dispatch_approved_by_user_id: Optional[int] = None
    dispatch_approved_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None

    created_at: datetime
    updated_at: datetime

    reporter: Optional[IncidentReporterSummary] = None
    ml_advisory: Optional[MLAdvisorySummary] = None
    media: List[IncidentMediaResponse] = []
    events: List[IncidentEventResponse] = []


class IncidentListResponse(BaseModel):
    items: List[IncidentResponse]
    total: int
    limit: int
    offset: int
