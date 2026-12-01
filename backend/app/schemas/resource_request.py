from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.ambulance import RESOURCE_APPROVAL_STATUSES


class ResourceRequestEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_type: str
    resource_id: int
    actor_user_id: Optional[int] = None
    actor_role: str
    from_status: Optional[str] = None
    to_status: str
    note: Optional[str] = None
    created_at: datetime


class ResourceRequestSummaryResponse(BaseModel):
    resource_type: str
    resource_id: int
    code: Optional[str] = None
    title: str
    approval_status: str
    approval_notes: Optional[str] = None
    is_active: bool
    operational_status: str
    submitted_by_user_id: Optional[int] = None
    submitted_by_email: Optional[str] = None
    contact_details: Optional[str] = None
    representative_name: Optional[str] = None
    supporting_info: Optional[str] = None
    latitude: float
    longitude: float
    details: Dict[str, Any]
    created_at: datetime


class ResourceRequestDetailResponse(ResourceRequestSummaryResponse):
    events: List[ResourceRequestEventResponse] = []


class ResourceRequestListResponse(BaseModel):
    items: List[ResourceRequestSummaryResponse]
    total: int


class ResourceRequestReviewPayload(BaseModel):
    approval_status: str
    reason: Optional[str] = Field(None, max_length=1000)

    @field_validator("approval_status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        val = (v or "").strip().upper()
        if val not in RESOURCE_APPROVAL_STATUSES:
            raise ValueError(
                f"approval_status must be one of: {', '.join(sorted(RESOURCE_APPROVAL_STATUSES))}."
            )
        return val


class ResourceMoreInfoResponsePayload(BaseModel):
    response_note: str = Field(..., min_length=3, max_length=2000)
    contact_details: Optional[str] = Field(None, max_length=255)
    base_location: Optional[str] = Field(None, max_length=255)
    representative_name: Optional[str] = Field(None, max_length=150)
    supporting_info: Optional[str] = Field(None, max_length=2000)

    @field_validator("response_note")
    @classmethod
    def validate_note(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 3:
            raise ValueError("Response note must be at least 3 characters.")
        return clean


class StaffCandidateResponse(BaseModel):
    id: int
    name: str
    email: str
    role: str
    credential_id: Optional[str] = None
    ambulance_id: Optional[int] = None
    hospital_id: Optional[int] = None
    is_active: bool
