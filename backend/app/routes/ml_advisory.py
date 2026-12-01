from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.incident import Incident
from app.routes.auth import require_roles
from app.schemas.accident import AccidentCreate, AccidentResponse, SensorDataInput
from app.schemas.incident import MLAdvisoryCreateRequest
from app.services.accident_service import AccidentService
from app.services.incident_service import IncidentService
from app.services.ml_service import MLServiceError, ml_service
from app.services.rate_limiter import rate_limit_dependency
from app.services.websocket_manager import ws_manager

router = APIRouter(prefix="/ml", tags=["ML Crash Advisory"])


class MLSimulateRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    scenario_name: Optional[str] = Field(None, max_length=120)
    address_label: Optional[str] = Field(None, max_length=255)
    sensor_data: SensorDataInput


@router.post("/simulate", status_code=status.HTTP_200_OK)
def simulate_ml_prediction(
    payload: MLSimulateRequest,
    _auth: dict = Depends(require_roles("Administrator")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="ml_advisory",
            limit_attr="RATE_LIMIT_ML_ADVISORY_MAX",
            window_attr="RATE_LIMIT_ML_ADVISORY_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Standalone AI Accident Detection Simulator endpoint (Administrator only).
    Runs the 29-feature Random Forest pipeline on hypothetical sensor telemetry and returns
    the prediction result ONLY. Never creates incidents, emergencies, dispatches, or alerts.
    """
    sensor_dict = {
        "gsensor": payload.sensor_data.gsensor,
        "gyro": payload.sensor_data.gyro,
        "gps_speed": payload.sensor_data.gps_speed,
        "vehiclesize": payload.sensor_data.vehiclesize,
        "gyro_is_hd": payload.sensor_data.gyro_is_hd,
    }
    try:
        result = ml_service.predict(sensor_dict)
    except MLServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"ML simulation failed: {exc}",
        )

    detected = bool(result["accident_detected"])
    prob = float(result["accident_probability"])
    threshold = float(result["threshold"])
    speeds = payload.sensor_data.gps_speed
    risk_level = "HIGH" if (detected and prob >= 0.7) else ("ELEVATED" if detected else "LOW")

    return {
        "advisory_only": True,
        "simulated": True,
        "scenario_name": payload.scenario_name,
        "prediction_label": "Accident Risk" if detected else "Normal Driving",
        "accident_detected": detected,
        "accident_probability": prob,
        "model_threshold": threshold,
        "risk_level": risk_level,
        "operational_records_created": False,
        "disclaimer": (
            "Standalone ML advisory simulation only — not a confirmed real-world accident. "
            "Zero incidents, emergencies, dispatches, or external notifications were created."
        ),
        "telemetry_summary": {
            "latitude": payload.latitude,
            "longitude": payload.longitude,
            "address_label": payload.address_label,
            "vehiclesize": payload.sensor_data.vehiclesize,
            "gyro_is_hd": payload.sensor_data.gyro_is_hd,
            "sample_count": len(payload.sensor_data.gsensor),
            "speed_min": min(speeds),
            "speed_max": max(speeds),
            "speed_drop": max(0.0, speeds[0] - speeds[-1]),
        },
    }


@router.post("/advisory", status_code=status.HTTP_201_CREATED)
def evaluate_ml_advisory(
    payload: MLAdvisoryCreateRequest,
    db: Session = Depends(get_db),
    _auth: dict = Depends(require_roles("Administrator", "Ambulance Staff", "Hospital Staff")),
    _rate_limit: None = Depends(
        rate_limit_dependency(
            scope="ml_advisory",
            limit_attr="RATE_LIMIT_ML_ADVISORY_MAX",
            window_attr="RATE_LIMIT_ML_ADVISORY_WINDOW_SECONDS",
            key_by="user_or_ip",
        )
    ),
):
    """
    Evaluate valid vehicle telemetry via AccidentDetectionML.
    Produces an advisory detection result only; positive detections queue as PENDING_VERIFICATION
    for human Administrator review and NEVER auto-verify, reject, or dispatch.
    """
    try:
        acc_create = AccidentCreate(
            latitude=payload.latitude,
            longitude=payload.longitude,
            sensor_data=payload.sensor_data,
            timestamp=payload.timestamp,
        )
        accident = AccidentService.register_accident(
            db=db,
            accident_in=acc_create,
            ml_svc=ml_service,
            source=payload.source,
            address_label=payload.address_label,
            description=payload.description,
            actor=_auth,
        )
        acc_resp = AccidentResponse.model_validate(accident)
        ws_manager.broadcast_sync("ACCIDENT_REGISTERED", acc_resp.model_dump(), db=db)

        linked_incident = (
            db.query(Incident).filter(Incident.ml_accident_id == accident.id).first()
        )
        incident_resp = (
            IncidentService.serialize_incident(db, IncidentService.get_incident_by_id(db, linked_incident.id))
            if linked_incident
            else None
        )
        if incident_resp is not None:
            ws_manager.broadcast_sync("INCIDENT_REPORTED", incident_resp.model_dump(), db=db)

        return {
            "advisory_only": True,
            "requires_admin_verification": bool(accident.accident_prediction),
            "disclaimer": (
                "Binary crash detection advisory only; does not assess injury severity or authorize automatic verification or dispatch."
            ),
            "accident": acc_resp,
            "incident": incident_resp,
        }
    except MLServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"ML advisory evaluation failed: {exc}",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to process ML advisory payload: {exc}",
        )
