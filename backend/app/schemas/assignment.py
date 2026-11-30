from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field, model_validator


class V1IncidentAssignRequest(BaseModel):
    ambulance_id: int = Field(..., ge=1)
    hospital_id: Optional[int] = Field(None, ge=1)
    notes: Optional[str] = Field(None, max_length=1000)


class V1AssignmentCreateRequest(BaseModel):
    incident_id: Optional[int] = Field(None, ge=1)
    emergency_id: Optional[int] = Field(None, ge=1)
    ambulance_id: int = Field(..., ge=1)
    hospital_id: Optional[int] = Field(None, ge=1)
    notes: Optional[str] = Field(None, max_length=1000)

    @model_validator(mode="after")
    def validate_target(self):
        if self.incident_id is None and self.emergency_id is None:
            raise ValueError("Either incident_id or emergency_id must be provided.")
        return self


class V1AssignmentResponse(BaseModel):
    id: int
    emergency_id: int
    incident_id: Optional[int] = None
    incident_reference_code: Optional[str] = None
    ambulance_id: int
    ambulance_code: Optional[str] = None
    ambulance_registration_number: str
    hospital_id: Optional[int] = None
    hospital_name: Optional[str] = None
    hospital_code: Optional[str] = None
    emergency_status: str
    incident_status: Optional[str] = None
    status: str
    assignment_timestamp: datetime
    warnings: List[str] = []


class V1AssignmentListResponse(BaseModel):
    items: List[V1AssignmentResponse]
    total: int
    limit: int
    offset: int
