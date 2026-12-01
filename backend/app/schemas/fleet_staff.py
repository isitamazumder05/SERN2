from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class AmbulanceStaffCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ambulance_id: int = Field(..., ge=1)
    staff_name: str = Field(..., min_length=2, max_length=120)
    staff_email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("staff_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 2:
            raise ValueError("Staff name must be at least 2 characters.")
        return clean

    @field_validator("staff_email")
    @classmethod
    def clean_email(cls, v: str) -> str:
        clean = (v or "").strip().lower()
        if "@" not in clean or "." not in clean.split("@")[-1]:
            raise ValueError("A valid email address is required.")
        return clean

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if not v or not v.strip() or len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        if not any(ch.isalpha() for ch in v) or not any(ch.isdigit() or not ch.isalnum() for ch in v):
            raise ValueError("Password must include at least one letter and one number or symbol.")
        return v


class AmbulanceStaffMemberResponse(BaseModel):
    id: int
    name: str
    email: str
    role: str
    ambulance_id: Optional[int] = None
    ambulance_code: Optional[str] = None
    registration_number: Optional[str] = None
    credential_id: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: Optional[datetime] = None


class AmbulanceStaffDirectoryResponse(BaseModel):
    items: List[AmbulanceStaffMemberResponse]
    total: int
