from datetime import datetime
import math
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


VALID_AMBULANCE_STATUSES = {
    "AVAILABLE",
    "ON_HOLD",
    "ASSIGNED",
    "EN_ROUTE",
    "AT_SCENE",
    "TRANSPORTING",
    "AT_HOSPITAL",
    "OUT_OF_SERVICE",
    "UNAVAILABLE",
}

V1_AMBULANCE_STATUSES = {
    "AVAILABLE",
    "ON_HOLD",
    "ASSIGNED",
    "EN_ROUTE",
    "AT_SCENE",
    "TRANSPORTING",
    "AT_HOSPITAL",
    "OUT_OF_SERVICE",
}

AMBULANCE_STATUS_LABELS = {
    "AVAILABLE": "Available",
    "ON_HOLD": "On Hold",
    "ASSIGNED": "Assigned",
    "EN_ROUTE": "En Route",
    "AT_SCENE": "At Scene",
    "TRANSPORTING": "Transporting",
    "AT_HOSPITAL": "At Hospital",
    "OUT_OF_SERVICE": "Out of Service",
    "UNAVAILABLE": "Unavailable",
}

VEHICLE_TYPES = {"ALS", "BLS", "ICU_MOBILE", "RAPID_RESPONSE", "FIRST_RESPONDER"}

RESOURCE_APPROVAL_STATUSES = {
    "SUBMITTED",
    "PENDING_REVIEW",
    "MORE_INFORMATION_REQUESTED",
    "APPROVED",
    "REJECTED",
    "SUSPENDED",
}


def normalize_ambulance_status(raw: str) -> str:
    cleaned = (raw or "").strip().upper().replace("-", "_").replace(" ", "_")
    if cleaned not in V1_AMBULANCE_STATUSES:
        raise ValueError(
            f"Invalid ambulance status '{raw}'. Allowed: {', '.join(AMBULANCE_STATUS_LABELS[s] for s in sorted(V1_AMBULANCE_STATUSES))}"
        )
    return cleaned


class AmbulanceCreate(BaseModel):
    registration_number: str = Field(..., min_length=2, max_length=100, description="Unique registration number")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Current latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Current longitude")
    status: Optional[str] = Field(default="AVAILABLE", description="Initial availability status")

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> str:
        if v is None:
            return "AVAILABLE"
        v_upper = v.upper()
        if v_upper not in VALID_AMBULANCE_STATUSES:
            raise ValueError(f"Invalid status '{v}'. Must be one of: {', '.join(sorted(VALID_AMBULANCE_STATUSES))}")
        return v_upper


class AmbulanceUpdate(BaseModel):
    registration_number: Optional[str] = Field(None, min_length=2, max_length=100)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    status: Optional[str] = None

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v_upper = v.upper()
        if v_upper not in VALID_AMBULANCE_STATUSES:
            raise ValueError(f"Invalid status '{v}'. Must be one of: {', '.join(sorted(VALID_AMBULANCE_STATUSES))}")
        return v_upper


class AmbulanceLocationUpdate(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Updated latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Updated longitude")


class AmbulanceTelemetry(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Live GPS latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Live GPS longitude")
    speed_kmh: Optional[float] = Field(45.0, ge=0.0, description="Current vehicle velocity in km/h")
    heading_deg: Optional[float] = Field(0.0, ge=0.0, le=360.0, description="Bearing angle in degrees")
    distance_remaining_km: Optional[float] = Field(None, ge=0.0, description="Distance remaining to target")
    eta_seconds: Optional[int] = Field(None, ge=0, description="Estimated time of arrival in seconds")
    status: Optional[str] = Field(None, description="Optional status transition e.g. EN_ROUTE, AT_SCENE")


class AmbulanceAvailabilityUpdate(BaseModel):
    status: str = Field(..., description="AVAILABLE or UNAVAILABLE")

    @field_validator("status")
    @classmethod
    def validate_availability(cls, v: str) -> str:
        v_upper = v.upper()
        if v_upper not in {"AVAILABLE", "UNAVAILABLE"}:
            raise ValueError("Availability status must be either 'AVAILABLE' or 'UNAVAILABLE'.")
        return v_upper


class AmbulanceResponse(BaseModel):
    id: int
    registration_number: str
    latitude: float
    longitude: float
    status: str
    last_updated: datetime
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Phase 2 v1 Fleet Schemas ---

class V1AmbulanceCreate(BaseModel):
    registration_number: str = Field(..., min_length=2, max_length=100)
    ambulance_code: str = Field(..., min_length=2, max_length=60)
    vehicle_type: str = Field(default="ALS")
    base_location: Optional[str] = Field(default=None, max_length=255)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    contact_details: Optional[str] = Field(default=None, max_length=255)
    supporting_info: Optional[str] = Field(default=None, max_length=2000)
    status: str = Field(default="AVAILABLE")
    assigned_staff_user_id: Optional[int] = None
    is_active: bool = Field(default=True)

    @field_validator("registration_number", "ambulance_code")
    @classmethod
    def validate_non_blank(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 2:
            raise ValueError("Identifier must be at least 2 characters.")
        return clean

    @field_validator("vehicle_type")
    @classmethod
    def validate_vehicle_type(cls, v: str) -> str:
        clean = (v or "").strip().upper().replace("-", "_").replace(" ", "_")
        if clean not in VEHICLE_TYPES:
            raise ValueError(f"Unsupported vehicle_type '{v}'. Allowed: {', '.join(sorted(VEHICLE_TYPES))}")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coord(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("Coordinates must be finite numbers.")
        return v

    @field_validator("status")
    @classmethod
    def validate_initial_status(cls, v: str) -> str:
        norm = normalize_ambulance_status(v)
        if norm not in {"AVAILABLE", "ON_HOLD", "OUT_OF_SERVICE"}:
            raise ValueError("Initial ambulance status must be Available, On Hold, or Out of Service.")
        return norm


class V1AmbulanceUpdate(BaseModel):
    registration_number: Optional[str] = Field(None, min_length=2, max_length=100)
    ambulance_code: Optional[str] = Field(None, min_length=2, max_length=60)
    vehicle_type: Optional[str] = None
    base_location: Optional[str] = Field(None, max_length=255)
    contact_details: Optional[str] = Field(None, max_length=255)
    supporting_info: Optional[str] = Field(None, max_length=2000)
    is_active: Optional[bool] = None

    @field_validator("vehicle_type")
    @classmethod
    def validate_vehicle_type(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip().upper().replace("-", "_").replace(" ", "_")
        if clean not in VEHICLE_TYPES:
            raise ValueError(f"Unsupported vehicle_type '{v}'. Allowed: {', '.join(sorted(VEHICLE_TYPES))}")
        return clean


class V1AmbulanceApprovalRequest(BaseModel):
    approval_status: str = Field(
        ...,
        description="SUBMITTED, PENDING_REVIEW, MORE_INFORMATION_REQUESTED, APPROVED, REJECTED, or SUSPENDED",
    )
    notes: Optional[str] = Field(None, max_length=1000)

    @field_validator("approval_status")
    @classmethod
    def validate_approval(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in RESOURCE_APPROVAL_STATUSES:
            raise ValueError(
                f"approval_status must be one of: {', '.join(sorted(RESOURCE_APPROVAL_STATUSES))}."
            )
        return val


class V1AmbulanceOnboardingRequest(BaseModel):
    registration_number: str = Field(..., min_length=2, max_length=100)
    ambulance_code: str = Field(..., min_length=2, max_length=60)
    vehicle_type: str = Field(default="ALS")
    base_location: str = Field(..., min_length=2, max_length=255)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    contact_details: str = Field(..., min_length=3, max_length=255)
    supporting_info: Optional[str] = Field(None, max_length=2000)

    @field_validator("registration_number", "ambulance_code", "base_location", "contact_details")
    @classmethod
    def validate_non_blank(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 2:
            raise ValueError("Field must not be blank.")
        return clean

    @field_validator("vehicle_type")
    @classmethod
    def validate_vehicle_type(cls, v: str) -> str:
        clean = (v or "").strip().upper().replace("-", "_").replace(" ", "_")
        if clean not in VEHICLE_TYPES:
            raise ValueError(f"Unsupported vehicle_type '{v}'. Allowed: {', '.join(sorted(VEHICLE_TYPES))}")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coord(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("Coordinates must be finite numbers.")
        return v


class V1AmbulanceAssignStaffRequest(BaseModel):
    user_id: Optional[int] = Field(None, description="Staff User ID to bind (null to unassign)")
    reassign: bool = Field(default=False, description="Transfer staff from an existing non-active unit")


class V1AmbulanceStatusUpdate(BaseModel):
    status: str = Field(...)
    notes: Optional[str] = Field(None, max_length=1000)

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        return normalize_ambulance_status(v)


class V1AmbulanceLocationUpdate(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    speed_kmh: Optional[float] = Field(None, ge=0.0, le=250.0)
    heading_deg: Optional[float] = Field(None, ge=0.0, le=360.0)

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coord(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("Coordinates must be finite numbers.")
        return v


class V1AssignedStaffSummary(BaseModel):
    id: int
    name: str
    email: str
    credential_id: Optional[str] = None


class V1ActiveAssignmentSummary(BaseModel):
    assignment_id: int
    emergency_id: int
    incident_id: Optional[int] = None
    incident_reference_code: Optional[str] = None
    hospital_id: Optional[int] = None
    emergency_status: str
    assignment_timestamp: datetime


class V1AmbulanceResponse(BaseModel):
    id: int
    registration_number: str
    ambulance_code: Optional[str] = None
    vehicle_type: str
    status: str
    status_label: str
    is_active: bool
    approval_status: str
    approval_notes: Optional[str] = None
    base_location: Optional[str] = None
    contact_details: Optional[str] = None
    supporting_info: Optional[str] = None
    registered_by_user_id: Optional[int] = None
    assigned_staff_user_id: Optional[int] = None
    assigned_staff: Optional[V1AssignedStaffSummary] = None
    latitude: float
    longitude: float
    last_location_at: Optional[datetime] = None
    location_freshness: str
    is_location_stale: bool
    location_age_seconds: Optional[int] = None
    last_updated: datetime
    active_assignment: Optional[V1ActiveAssignmentSummary] = None
    last_updated: datetime
    created_at: datetime


class V1AmbulanceListResponse(BaseModel):
    items: list[V1AmbulanceResponse]
    total: int
    limit: int
    offset: int


class V1AmbulanceFleetItem(BaseModel):
    """Sanitized read-only fleet directory item for Ambulance Staff visibility (omits private staff info)."""

    id: int
    ambulance_code: Optional[str] = None
    registration_number: str
    vehicle_type: str
    base_location: Optional[str] = None
    approval_status: str
    status: str
    status_label: str
    is_active: bool
    is_own_unit: bool = False
    last_location_at: Optional[datetime] = None
    location_freshness: str
    is_location_stale: bool
    location_age_seconds: Optional[int] = None
    last_updated: datetime


class V1AmbulanceFleetListResponse(BaseModel):
    items: list[V1AmbulanceFleetItem]
    total: int
