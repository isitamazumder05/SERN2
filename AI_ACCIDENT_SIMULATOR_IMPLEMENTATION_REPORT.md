# SERN 2.0 — AI Accident Detection Simulator Implementation Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Initial Gap Analysis

1. **Existing ML Backend**:
   - `AccidentDetectionML/models/accident_detection_final.pkl` (`RandomForestClassifier` pipeline) was already loaded via [ml_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ml_service.py) and [predictor.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/predictor.py).
   - [feature_extraction.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/feature_extraction.py) enforces the exact 29-feature schema (`vehiclesize`, `gyro_is_hd`, `acc_*`, `gyro_*`, `speed_*`) from `(gsensor, gyro, gps_speed, vehiclesize, gyro_is_hd)`.
   - `POST /api/v1/ml/advisory` ([ml_advisory.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ml_advisory.py)) already evaluated telemetry and queued positive detections as `PENDING_VERIFICATION` incidents without auto-verifying or dispatching.
2. **Missing Capabilities**:
   - **No Simulator UI** existed in the React frontend.
   - **Simulated Incident Labelling & External Notification Isolation**: `IncidentResponse` lacked an explicit `is_simulated` flag, and downstream dispatch/status notifications did not explicitly suppress external Twilio/FCM calls for `ACCIDENT_SIMULATOR` incidents.

---

## 2. Files Changed

### Backend
- [backend/app/schemas/incident.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/incident.py) — added `is_simulated: bool = False` to `IncidentResponse`.
- [backend/app/services/incident_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/incident_service.py) — populated `is_simulated = incident.source in {"ACCIDENT_SIMULATOR", "SIMULATED"}` and passed `allow_external=not is_sim` in `_notify_citizen`.
- [backend/app/services/notification_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/notification_service.py) — added `allow_external: bool = True` guard to `record_notification` (records `SIMULATED_ISOLATED` and skips Twilio/FCM when `False`).
- [backend/app/services/assignment_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/assignment_service.py) — passed `allow_external=not is_sim` for assignment notifications.
- [backend/app/services/fleet_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/fleet_service.py) — passed `allow_external=not is_sim` for active-mission hospital alerts.

### Frontend
- [frontend/src/services/operationsService.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/operationsService.js) — added `runMlAdvisorySimulator(token, payload)` calling `POST /v1/ml/advisory`.
- [frontend/src/components/portal/admin/AdminAiSimulatorPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminAiSimulatorPanel.jsx) — implemented the **AI Accident Detection Simulator** with all 4 scenarios (`Severe High-Speed Collision`, `Rollover Crash`, `Normal Smooth Driving`, `Sudden Hard Braking (Near-Miss)`), latitude/longitude/vehicle-size inputs, telemetry preview (speeds, G-force triples, gyroscope triples, HD Gyro status), `Transmit Sensor Data & Run AI Model`, and real Random Forest prediction/probability/threshold display.
- [frontend/src/components/portal/AdminPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AdminPortal.jsx) — integrated `AI Simulator` tab in the Administrator Operations Center.
- [frontend/src/components/portal/admin/AdminIncidentsPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminIncidentsPanel.jsx) — added visible `SIMULATED` badge on simulated incident rows.

*(No changes were made to `AccidentDetectionML/models/accident_detection_final.pkl`, `predictor.py`, or `feature_extraction.py`.)*

---

## 3. Database Migrations

- No separate schema migration was required for Part B (`Incident.source` already stores `"ACCIDENT_SIMULATOR"`).

---

## 4. API Changes

- Uses the existing authenticated `POST /api/v1/ml/advisory` endpoint with `source="ACCIDENT_SIMULATOR"`.
- `IncidentResponse` now includes `is_simulated: bool` so simulated candidates are unambiguously identified in API responses and UI tables.

---

## 5. Security & Human-in-the-Loop Controls

- **RBAC**: `Public Citizen` cannot access `/api/v1/ml/advisory` (`403 Forbidden`); Simulator UI is mounted inside `AdminPortal`.
- **Advisory Only**: Positive detections (`Severe High-Speed Collision`: `42.32%` vs `33.57%` threshold; `Rollover Crash`: `46.86%` vs `33.57%` threshold) create only `PENDING_VERIFICATION` incident candidates labeled `SIMULATED`.
- **No False Accidents**: `Normal Smooth Driving` (`0.28%`) and `Sudden Hard Braking (Near-Miss)` (`12.26%`) evaluate below threshold and create **no** incident or emergency records.
- **Zero Auto-Dispatch & External Isolation**: No `Emergency` or `Assignment` is created by the simulator, and `allow_external=False` prevents Twilio SMS or FCM push alerts from ever firing for simulated incidents.

---

## 6. Test Results

- **Backend (`python -m pytest -q`)**: `127 passed, 1 warning` (including `test_part_b_ai_simulator_scenarios_isolation_and_safety` in [test_m7_resource_onboarding_and_simulator.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_resource_onboarding_and_simulator.py)).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Build (`npm run build`)**: Passed (`2,343` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`; Alembic head: `0007_m7_resource_onboarding`.

---

## 7. Known Limitations & Remaining Work

- **Static Preset Telemetry**: Each scenario generates representative fixed time-series telemetry arrays rather than streaming live hardware CAN-bus sensors.
- **Binary Classification Only**: Per `AccidentDetectionML`, the model outputs binary crash detection + probability, not injury severity or multi-class collision typing.
- **Remaining Work**: Optional future live telemetry streaming adapter if physical vehicle OBD/IoT hardware is integrated.
