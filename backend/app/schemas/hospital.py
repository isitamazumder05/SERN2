from datetime import datetime
import math
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HOSPITAL_AVAILABILITY_STATUSES = {"OPEN", "LIMITED", "FULL", "CLOSED", "UNKNOWN"}
REPORTABLE_AVAILABILITY_STATUSES = {"OPEN", "LIMITED", "FULL", "CLOSED"}
RESOURCE_APPROVAL_STATUSES = {
    "SUBMITTED",
    "PENDING_REVIEW",
    "MORE_INFORMATION_REQUESTED",
    "APPROVED",
    "REJECTED",
    "SUSPENDED",
}


class HospitalCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255, description="Hospital name")
    address: str = Field(..., min_length=5, max_length=500, description="Physical address")
    latitude: float = Field(..., ge=-90.0, le=90.0, description="Hospital latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="Hospital longitude")
    contact_information: str = Field(..., min_length=3, max_length=255, description="Phone, emergency hotline or email")
    is_active: bool = Field(default=True, description="Active status")


class HospitalUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    address: Optional[str] = Field(None, min_length=5, max_length=500)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    contact_information: Optional[str] = Field(None, min_length=3, max_length=255)
    is_active: Optional[bool] = None


class HospitalResponse(BaseModel):
    id: int
    name: str
    address: str
    latitude: float
    longitude: float
    contact_information: str
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Phase 2 v1 Hospital Schemas ---

class V1HospitalCreate(BaseModel):
    hospital_code: str = Field(..., min_length=2, max_length=60)
    name: str = Field(..., min_length=2, max_length=255)
    address: str = Field(..., min_length=5, max_length=500)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    contact_information: str = Field(..., min_length=3, max_length=255)
    representative_name: Optional[str] = Field(default=None, max_length=150)
    supporting_info: Optional[str] = Field(default=None, max_length=2000)
    facilities: List[str] = Field(default_factory=lambda: ["EMERGENCY"])
    is_active: bool = Field(default=True)

    general_beds_total: int = Field(default=0, ge=0)
    general_beds_available: int = Field(default=0, ge=0)
    icu_beds_total: int = Field(default=0, ge=0)
    icu_beds_available: int = Field(default=0, ge=0)
    trauma_capacity_total: int = Field(default=0, ge=0)
    trauma_capacity_available: int = Field(default=0, ge=0)
    availability_status: str = Field(default="UNKNOWN")
    capacity_reported: bool = Field(default=False, description="True only if live capacity counts are explicitly supplied at registration")

    @field_validator("hospital_code", "name", "address", "contact_information")
    @classmethod
    def validate_trimmed(cls, v: str) -> str:
        clean = (v or "").strip()
        if not clean:
            raise ValueError("Field cannot be blank.")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coord(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("Coordinates must be finite numbers.")
        return v

    @field_validator("facilities")
    @classmethod
    def validate_facilities(cls, v: List[str]) -> List[str]:
        cleaned = []
        seen = set()
        for item in v or []:
            tag = (item or "").strip().upper()
            if tag and tag not in seen:
                seen.add(tag)
                cleaned.append(tag)
        return cleaned

    @field_validator("availability_status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in HOSPITAL_AVAILABILITY_STATUSES:
            raise ValueError(f"Invalid availability_status '{v}'.")
        return val

    @model_validator(mode="after")
    def validate_bed_bounds(self):
        if self.general_beds_available > self.general_beds_total:
            raise ValueError("general_beds_available cannot exceed general_beds_total.")
        if self.icu_beds_available > self.icu_beds_total:
            raise ValueError("icu_beds_available cannot exceed icu_beds_total.")
        if self.trauma_capacity_available > self.trauma_capacity_total:
            raise ValueError("trauma_capacity_available cannot exceed trauma_capacity_total.")
        return self


class V1HospitalUpdate(BaseModel):
    hospital_code: Optional[str] = Field(None, min_length=2, max_length=60)
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    address: Optional[str] = Field(None, min_length=5, max_length=500)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    contact_information: Optional[str] = Field(None, min_length=3, max_length=255)
    representative_name: Optional[str] = Field(None, max_length=150)
    supporting_info: Optional[str] = Field(None, max_length=2000)
    facilities: Optional[List[str]] = None
    is_active: Optional[bool] = None

    @field_validator("facilities")
    @classmethod
    def validate_facilities(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        cleaned = []
        seen = set()
        for item in v:
            tag = (item or "").strip().upper()
            if tag and tag not in seen:
                seen.add(tag)
                cleaned.append(tag)
        return cleaned


class V1HospitalApprovalRequest(BaseModel):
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


class V1HospitalAssignStaffRequest(BaseModel):
    user_id: Optional[int] = Field(None, description="Hospital Staff User ID to bind (null to unassign)")
    reassign: bool = Field(default=False, description="Transfer staff from an existing non-active hospital")


class V1HospitalOnboardingRequest(BaseModel):
    hospital_code: str = Field(..., min_length=2, max_length=60)
    name: str = Field(..., min_length=2, max_length=255)
    address: str = Field(..., min_length=5, max_length=500)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    contact_information: str = Field(..., min_length=3, max_length=255)
    representative_name: str = Field(..., min_length=2, max_length=150)
    supporting_info: Optional[str] = Field(None, max_length=2000)
    facilities: List[str] = Field(default_factory=lambda: ["EMERGENCY", "TRAUMA", "ICU"])
    general_beds_total: int = Field(default=0, ge=0)
    general_beds_available: int = Field(default=0, ge=0)
    icu_beds_total: int = Field(default=0, ge=0)
    icu_beds_available: int = Field(default=0, ge=0)
    trauma_capacity_total: int = Field(default=0, ge=0)
    trauma_capacity_available: int = Field(default=0, ge=0)

    @field_validator("hospital_code", "name", "address", "contact_information", "representative_name")
    @classmethod
    def validate_trimmed(cls, v: str) -> str:
        clean = (v or "").strip()
        if not clean:
            raise ValueError("Field cannot be blank.")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coord(cls, v: float) -> float:
        if math.isnan(v) or math.isinf(v):
            raise ValueError("Coordinates must be finite numbers.")
        return v

    @field_validator("facilities")
    @classmethod
    def validate_facilities(cls, v: List[str]) -> List[str]:
        cleaned = []
        seen = set()
        for item in v or []:
            tag = (item or "").strip().upper()
            if tag and tag not in seen:
                seen.add(tag)
                cleaned.append(tag)
        return cleaned

    @model_validator(mode="after")
    def validate_bed_bounds(self):
        if self.general_beds_available > self.general_beds_total:
            raise ValueError("general_beds_available cannot exceed general_beds_total.")
        if self.icu_beds_available > self.icu_beds_total:
            raise ValueError("icu_beds_available cannot exceed icu_beds_total.")
        if self.trauma_capacity_available > self.trauma_capacity_total:
            raise ValueError("trauma_capacity_available cannot exceed trauma_capacity_total.")
        return self


class V1HospitalCapacityUpdate(BaseModel):
    general_beds_total: int = Field(..., ge=0)
    general_beds_available: int = Field(..., ge=0)
    icu_beds_total: int = Field(..., ge=0)
    icu_beds_available: int = Field(..., ge=0)
    trauma_capacity_total: int = Field(..., ge=0)
    trauma_capacity_available: int = Field(..., ge=0)
    availability_status: str = Field(...)
    note: Optional[str] = Field(None, max_length=500)

    @field_validator("availability_status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in REPORTABLE_AVAILABILITY_STATUSES:
            raise ValueError(
                f"availability_status must be one of: {', '.join(sorted(REPORTABLE_AVAILABILITY_STATUSES))}"
            )
        return val

    @model_validator(mode="after")
    def validate_capacity_bounds(self):
        if self.general_beds_available > self.general_beds_total:
            raise ValueError("general_beds_available cannot exceed general_beds_total.")
        if self.icu_beds_available > self.icu_beds_total:
            raise ValueError("icu_beds_available cannot exceed icu_beds_total.")
        if self.trauma_capacity_available > self.trauma_capacity_total:
            raise ValueError("trauma_capacity_available cannot exceed trauma_capacity_total.")
        return self


class V1HospitalCapacityHistoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    hospital_id: int
    updated_by_user_id: Optional[int] = None
    general_beds_total: int
    general_beds_available: int
    icu_beds_total: int
    icu_beds_available: int
    trauma_capacity_total: int
    trauma_capacity_available: int
    availability_status: str
    note: Optional[str] = None
    recorded_at: datetime


class V1HospitalCapacityHistoryListResponse(BaseModel):
    items: List[V1HospitalCapacityHistoryItem]
    total: int
    limit: int
    offset: int


class V1HospitalResponse(BaseModel):
    id: int
    hospital_code: Optional[str] = None
    name: str
    address: str
    latitude: float
    longitude: float
    contact_information: str
    is_active: bool
    approval_status: str
    approval_notes: Optional[str] = None
    representative_name: Optional[str] = None
    supporting_info: Optional[str] = None
    registered_by_user_id: Optional[int] = None
    facilities: List[str] = []

    general_beds_total: int
    general_beds_available: int
    icu_beds_total: int
    icu_beds_available: int
    trauma_capacity_total: int
    trauma_capacity_available: int
    availability_status: str

    capacity_updated_at: Optional[datetime] = None
    capacity_freshness: str
    is_capacity_stale: bool
    capacity_age_seconds: Optional[int] = None
    active_incoming_count: int = 0
    created_at: datetime


class V1HospitalListResponse(BaseModel):
    items: List[V1HospitalResponse]
    total: int
    limit: int
    offset: int


class V1HospitalNetworkItem(BaseModel):
    """Sanitized read-only network directory item for Hospital Staff visibility (omits private staff info)."""

    id: int
    hospital_code: Optional[str] = None
    name: str
    address: str
    facilities: List[str] = []
    approval_status: str
    is_active: bool
    is_own_hospital: bool = False
    availability_status: str
    general_beds_total: int
    general_beds_available: int
    icu_beds_total: int
    icu_beds_available: int
    trauma_capacity_total: int
    trauma_capacity_available: int
    capacity_updated_at: Optional[datetime] = None
    capacity_freshness: str
    is_capacity_stale: bool
    capacity_age_seconds: Optional[int] = None


class V1HospitalNetworkListResponse(BaseModel):
    items: List[V1HospitalNetworkItem]
    total: int
