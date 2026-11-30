from datetime import datetime
import logging
from typing import Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.models.accident import Accident
from app.models.emergency import Emergency
from app.models.incident import Incident, IncidentEvent
from app.schemas.accident import AccidentCreate, AccidentValidationRequest
from app.services.audit_service import AuditService
from app.services.ml_service import MLService, MLServiceError
from app.services.dispatch_service import DispatchService
from app.config import settings
from app.utils.datetime_utils import utc_now

logger = logging.getLogger("sern.accidents")


class AccidentNotFoundError(Exception):
    """Raised when an accident ID cannot be found in the database."""
    pass


class AccidentValidationError(Exception):
    """Raised when accident validation preconditions or business rules are violated."""
    pass


class AccidentService:
    """Service handling accident ingestion, ML prediction evaluation, and validation."""

    @staticmethod
    def register_accident(
        db: Session,
        accident_in: AccidentCreate,
        ml_svc: MLService,
        *,
        source: str = "ML_TELEMETRY",
        address_label: Optional[str] = None,
        description: Optional[str] = None,
        actor: Optional[dict] = None,
    ) -> Accident:
        sensor_dict = {
            "gsensor": accident_in.sensor_data.gsensor,
            "gyro": accident_in.sensor_data.gyro,
            "gps_speed": accident_in.sensor_data.gps_speed,
            "vehiclesize": accident_in.sensor_data.vehiclesize,
            "gyro_is_hd": accident_in.sensor_data.gyro_is_hd
        }

        # Invoke ML model adapter
        prediction_result = ml_svc.predict(sensor_dict)

        accident_detected = prediction_result["accident_detected"]
        accident_probability = prediction_result["accident_probability"]
        threshold = prediction_result["threshold"]

        # ML output never verifies or dispatches on its own; positive candidates queue as advisory PENDING_VERIFICATION.
        validation_status = "PENDING" if accident_detected else "NORMAL"

        accident = Accident(
            latitude=accident_in.latitude,
            longitude=accident_in.longitude,
            timestamp=accident_in.timestamp or utc_now(),
            sensor_data=sensor_dict,
            vehicle_size=accident_in.sensor_data.vehiclesize,
            gyro_is_hd=accident_in.sensor_data.gyro_is_hd,
            accident_prediction=accident_detected,
            accident_probability=accident_probability,
            model_threshold=threshold,
            validation_status=validation_status
        )

        db.add(accident)
        db.flush()

        # Bridge positive ML detections into the unified verification queue as advisory-only incidents
        if accident_detected:
            incident = Incident(
                reference_code=f"INC-{utc_now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}",
                source=source,
                category="ROAD_CRASH",
                severity="HIGH" if accident_probability >= 0.7 else "MODERATE",
                description=(
                    description.strip()
                    if description and description.strip()
                    else f"Telemetry crash candidate flagged by ML advisory model (score {accident_probability:.1%})."
                ),
                incident_timestamp=accident.timestamp,
                latitude=accident.latitude,
                longitude=accident.longitude,
                address_label=address_label.strip() if address_label else None,
                status="PENDING_VERIFICATION",
                ml_accident_id=accident.id,
            )
            db.add(incident)
            db.flush()
            db.add(
                IncidentEvent(
                    incident_id=incident.id,
                    actor_role="ML_ADVISORY",
                    from_status=None,
                    to_status="PENDING_VERIFICATION",
                    note=f"ML advisory crash detection queued (probability={accident_probability:.4f}, threshold={threshold:.4f}).",
                )
            )
            AuditService.record(
                db,
                action="ML_ADVISORY_INCIDENT_CREATED",
                entity_type="incident",
                entity_id=incident.id,
                actor=actor,
                after_state={
                    "status": incident.status,
                    "source": source,
                    "ml_accident_id": accident.id,
                    "accident_probability": accident_probability,
                },
                commit=False,
            )

        db.commit()
        db.refresh(accident)

        logger.info(
            "Registered accident candidate ID %s. Detected: %s (Prob: %.4f, Thresh: %.4f, Status: %s)",
            accident.id, accident_detected, accident_probability, threshold, validation_status
        )

        return accident

    @staticmethod
    def validate_accident(
        db: Session,
        accident_id: int,
        val_req: AccidentValidationRequest
    ) -> Tuple[Accident, Optional[Emergency]]:
        """
        Explicit confirmation/validation mechanism.
        Safeguard: A normal prediction does not trigger emergency creation.
        A validated accident creates an Emergency, strictly preventing duplicates.
        """
        accident = db.query(Accident).filter(Accident.id == accident_id).first()
        if not accident:
            raise AccidentNotFoundError(f"Accident with ID {accident_id} not found.")

        emergency = None
        linked_incident = db.query(Incident).filter(Incident.ml_accident_id == accident.id).first()

        if val_req.confirmed:
            if val_req.auto_dispatch is True:
                raise AccidentValidationError(
                    "Automatic dispatch on accident validation is disabled. Dispatch requires explicit Administrator approval and assignment via /api/v1/incidents/{id}/approve-dispatch and /api/v1/assignments."
                )
            if not accident.accident_prediction:
                raise AccidentValidationError(
                    "Cannot validate an event as an emergency when no accident was detected by the ML model."
                )

            if accident.validation_status in {"NORMAL", "REJECTED", "FALSE_ALARM"}:
                raise AccidentValidationError(
                    f"Cannot confirm an emergency for an accident with validation status '{accident.validation_status}'."
                )

            accident.validation_status = "VALIDATED"
            accident.validation_notes = val_req.validation_notes

            emergency = db.query(Emergency).filter(Emergency.accident_id == accident.id).first()
            if not emergency:
                emergency = Emergency(
                    accident_id=accident.id,
                    status="PENDING"
                )
                db.add(emergency)
                db.commit()
                db.refresh(emergency)
                logger.info("Created new Emergency #%s for validated accident #%s", emergency.id, accident.id)
            else:
                logger.info("Emergency #%s already exists for accident #%s (duplicate prevented)", emergency.id, accident.id)

            # M6 safeguard: ML/accident validation must NEVER automatically dispatch an ambulance.
            if linked_incident:
                now = utc_now()
                old_status = linked_incident.status
                linked_incident.emergency_id = emergency.id
                linked_incident.verified_at = linked_incident.verified_at or now
                if old_status in {"PENDING_VERIFICATION", "MORE_INFO_REQUESTED"}:
                    linked_incident.status = "VERIFIED"
                linked_incident.verification_reason = val_req.validation_notes
                if old_status != linked_incident.status:
                    db.add(
                        IncidentEvent(
                            incident_id=linked_incident.id,
                            actor_role="Administrator",
                            from_status=old_status,
                            to_status=linked_incident.status,
                            note=val_req.validation_notes or "Validated via telemetry endpoint.",
                        )
                    )

        else:
            accident.validation_status = "REJECTED"
            accident.validation_notes = val_req.validation_notes or "Marked as false alarm / rejected."

            existing_emergency = db.query(Emergency).filter(Emergency.accident_id == accident.id).first()
            if existing_emergency and existing_emergency.status == "PENDING":
                existing_emergency.status = "CANCELLED"
                db.add(existing_emergency)

            if linked_incident and linked_incident.status != "REJECTED":
                old_status = linked_incident.status
                linked_incident.status = "REJECTED"
                linked_incident.verification_reason = accident.validation_notes
                linked_incident.resolved_at = utc_now()
                db.add(
                    IncidentEvent(
                        incident_id=linked_incident.id,
                        actor_role="Administrator",
                        from_status=old_status,
                        to_status="REJECTED",
                        note=accident.validation_notes,
                    )
                )

        db.commit()
        db.refresh(accident)
        if emergency:
            db.refresh(emergency)

        return accident, emergency
