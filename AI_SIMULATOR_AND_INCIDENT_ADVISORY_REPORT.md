# SERN 2.0 — AI Simulator & Incident Queue ML Advisory Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Root Cause Analysis

### Problem A — AI Accident Detection Simulator Creating Incidents
- **Previous Behavior**: [AdminAiSimulatorPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminAiSimulatorPanel.jsx) called `operationsService.runMlAdvisorySimulator` → `POST /api/v1/ml/advisory` ([ml_advisory.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ml_advisory.py)).
- **Why It Created Incidents**: `POST /api/v1/ml/advisory` invoked `AccidentService.register_accident()` ([accident_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/accident_service.py#L78-L120)), which persisted an `Accident` row and — whenever `accident_detected == True` — created a new `Incident` (`PENDING_VERIFICATION`), `IncidentEvent`, `AuditLog`, and WebSocket `INCIDENT_REPORTED` broadcast.

### Problem B — Incident Queue ML Advisory Validation Errors
- **Previous Behavior**: In [AdminIncidentsPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminIncidentsPanel.jsx), the **Run AccidentDetectionML Advisory Evaluation** form collected single scalar numbers (`gsensor: '2.85'`, `gyro: '0.62'`, `gps_speed: '54.0'`) and sent them to `POST /api/v1/incidents/{incident_id}/ml-advisory`.
- **Why Three `Input should be a valid list` Errors Occurred**: [incidents.py:422-425](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/incidents.py#L422-L425) validates the request body with `SensorDataInput` ([accident.py:6-12](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/accident.py#L6-L12)), which requires:
  - `gsensor: List[List[float]]` (array of `[X, Y, Z]` triples)
  - `gyro: List[List[float]]` (array of `[X, Y, Z]` triples)
  - `gps_speed: List[float]` (array of speed values)
  - `vehiclesize: str`, `gyro_is_hd: bool`
  Sending scalar floats for those three fields triggered three Pydantic v2 `list_type` errors.

---

## 2. Files & Endpoints Changed

### Backend
- [backend/app/routes/ml_advisory.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ml_advisory.py)
  - Added `MLSimulateRequest` and `POST /api/v1/ml/simulate` (`Administrator` only, rate-limited).
  - Calls `ml_service.predict(sensor_dict)` directly (29-feature Random Forest pipeline + validated threshold) and returns prediction, probability, threshold, risk level (`LOW` / `ELEVATED` / `HIGH`), advisory disclaimer, and telemetry summary with **zero database mutations**.
  - Existing `POST /api/v1/ml/advisory` and `POST /api/v1/incidents/{incident_id}/ml-advisory` remain intact with strict `SensorDataInput` validation.

### Frontend
- [frontend/src/services/operationsService.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/operationsService.js) — updated `runMlAdvisorySimulator` to call `POST /v1/ml/simulate`.
- [frontend/src/components/portal/admin/AdminAiSimulatorPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminAiSimulatorPanel.jsx) — updated to render standalone ML predictions (`Accident Risk` vs `Normal Driving`, probability %, validated threshold %, risk classification, telemetry summary, and explicit confirmation that zero operational records were created).
- [frontend/src/components/portal/AdminPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AdminPortal.jsx) — updated `AdminAiSimulatorPanel` props (removed incident-queue redirect/reload coupling).
- [frontend/src/components/portal/admin/AdminIncidentsPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminIncidentsPanel.jsx) — replaced the 3 scalar inputs with valid multi-sample `gsensor` (`[[X,Y,Z], ...]`), `gyro` (`[[X,Y,Z], ...]`), `gps_speed` (`[s1, s2, ...]`), `vehiclesize`, `gyro_is_hd` controls plus `Load High-Impact Sample` / `Load Normal Sample` presets, and enhanced the attached `ml_advisory` display.

### Tests
- [backend/tests/test_m7_resource_onboarding_and_simulator.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_resource_onboarding_and_simulator.py) — added `test_part_b_standalone_ai_simulator_zero_db_mutations` and `test_part_b_incident_queue_ml_advisory_attaches_without_duplication`.

---

## 3. Workflow Separation & Data Integrity

| Aspect | A. AI Accident Detection Simulator | B. Incident Queue ML Advisory |
|---|---|---|
| **Endpoint** | `POST /api/v1/ml/simulate` | `POST /api/v1/incidents/{incident_id}/ml-advisory` |
| **Purpose** | Test hypothetical driving telemetry | Evaluate an existing registered incident |
| **Schema** | `MLSimulateRequest` (`SensorDataInput`) | `SensorDataInput` |
| **Database Effect** | **Zero** operational writes (`Accident`, `Incident`, `Emergency`, `Assignment`, `Notification` = 0) | Attaches `ml_accident_id` to the existing `Incident`, adds `IncidentEvent` + `AuditLog` (`Incident.count()` unchanged) |
| **Human-in-the-Loop** | Advisory prediction only (`Accident Risk` / `Normal Driving`) | Preserves incident status (`PENDING_VERIFICATION`); Admin verification & dispatch approval remain separate |

---

## 4. Verification Results

- **Backend (`python -m pytest -q`)**: `128 passed, 1 warning` (including repeated runs of all 4 simulator scenarios with zero DB mutations, Incident Queue ML advisory attachment, strict 422 validation on scalar inputs, and all M1–M7 regression tests).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Build (`npm run build`)**: Passed (`2,343` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`.
- **Alembic Head (`python -m alembic current`)**: `0007_m7_resource_onboarding (head)`.
- **ML Model**: `AccidentDetectionML/models/accident_detection_final.pkl` untouched.

---

## 5. Known Limitations

- `POST /api/v1/incidents/{incident_id}/ml-advisory` enforces one attached ML advisory record per incident (`Incident.ml_accident_id is not None` returns `409 Conflict` to preserve audit history).
- Remember to restart the local `uvicorn` backend if it was running prior to adding `POST /api/v1/ml/simulate`.
