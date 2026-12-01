from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class StaffInvitationCreateRequest(BaseModel):
    hospital_id: int = Field(..., ge=1)
    staff_name: str = Field(..., min_length=2, max_length=120)
    staff_email: str = Field(..., min_length=5, max_length=255)
    expires_in_hours: Optional[int] = Field(None, ge=1, le=720)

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


class StaffInvitationRevokeRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)


class StaffInvitationActivateRequest(BaseModel):
    """Activation payload strictly forbids client-supplied role or hospital_id."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=256)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("token")
    @classmethod
    def clean_token(cls, v: str) -> str:
        clean = (v or "").strip()
        if len(clean) < 16:
            raise ValueError("Invalid or malformed activation token.")
        return clean

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if not v or not v.strip() or len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return v


class StaffInvitationResponse(BaseModel):
    id: int
    hospital_id: int
    hospital_code: Optional[str] = None
    hospital_name: str
    staff_name: str
    staff_email: str
    status: str
    delivery_mode: str
    requires_manual_delivery: bool
    expires_at: datetime
    activated_user_id: Optional[int] = None
    activated_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    revoke_reason: Optional[str] = None
    created_at: datetime
    one_time_activation_url: Optional[str] = None


class StaffInvitationValidationResponse(BaseModel):
    valid: bool
    staff_name: str
    staff_email: str
    hospital_id: int
    hospital_code: Optional[str] = None
    hospital_name: str
    expires_at: datetime


class StaffActivationResultResponse(BaseModel):
    success: bool
    message: str
    user_id: int
    name: str
    email: str
    role: str
    hospital_id: int
    hospital_code: Optional[str] = None
    hospital_name: str


class BoundStaffSummary(BaseModel):
    id: int
    name: str
    email: str
    credential_id: Optional[str] = None
    is_active: bool


class HospitalStaffDirectoryRow(BaseModel):
    hospital_id: int
    hospital_code: Optional[str] = None
    hospital_name: str
    approval_status: str
    is_active: bool
    assigned_staff_count: int
    assigned_staff: List[BoundStaffSummary] = []


class HospitalStaffOverviewSummary(BaseModel):
    total_approved_hospitals: int
    hospitals_with_staff: int
    hospitals_without_staff: int
    pending_invitations: int
    activated_staff_accounts: int
    expired_or_revoked_invitations: int


class HospitalStaffOverviewResponse(BaseModel):
    smtp_configured: bool
    summary: HospitalStaffOverviewSummary
    hospitals: List[HospitalStaffDirectoryRow]
    invitations: List[StaffInvitationResponse]


class DirectHospitalStaffCreateRequest(BaseModel):
    """Direct local-dev/demo hospital staff provisioning payload (forbids client role override)."""

    model_config = ConfigDict(extra="forbid")

    hospital_id: int = Field(..., ge=1)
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
            raise ValueError("Initial password must be at least 8 characters.")
        return v


class DirectHospitalStaffCreateResponse(BaseModel):
    success: bool
    message: str
    user_id: int
    name: str
    email: str
    role: str
    hospital_id: int
    hospital_code: Optional[str] = None
    hospital_name: str
    is_active: bool


class HospitalStaffMemberResponse(BaseModel):
    id: int
    name: str
    email: str
    role: str
    hospital_id: Optional[int] = None
    hospital_code: Optional[str] = None
    hospital_name: Optional[str] = None
    credential_id: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: Optional[datetime] = None


class HospitalStaffDirectoryListResponse(BaseModel):
    items: List[HospitalStaffMemberResponse]
    total: int


class StaffPasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: Optional[str] = Field(None, min_length=8, max_length=128)
    generate_temporary: bool = Field(default=False)
    reason: Optional[str] = Field(None, max_length=500)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if not v.strip() or len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        if not any(ch.isalpha() for ch in v) or not any(ch.isdigit() or not ch.isalnum() for ch in v):
            raise ValueError("Password must include at least one letter and one number or symbol.")
        return v


class StaffPasswordResetResponse(BaseModel):
    success: bool
    message: str
    user_id: int
    email: str
    sessions_revoked: bool
    temporary_password: Optional[str] = None


class StaffAccountStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool
    reason: Optional[str] = Field(None, max_length=500)


class StaffAccountStatusResponse(BaseModel):
    success: bool
    message: str
    user_id: int
    email: str
    is_active: bool
    hospital_id: Optional[int] = None
    sessions_revoked: bool
