# SERN 2.0 — Human-in-the-Loop Resource Onboarding & Coordination Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Initial Gap Analysis

Prior to this implementation, SERN2 already had `Ambulance` and `Hospital` tables with `approval_status`, `approval_notes`, `assigned_staff_user_id`, `registered_by_user_id`, capacity history, `FleetService`, `HospitalService`, `NotificationService`, and `AuditService`. However, the following gaps prevented end-to-end human-in-the-loop onboarding:

1. **No Staff Self-Service Registration**: `POST /api/v1/ambulances` and `POST /api/v1/hospitals` were `Administrator`-only and immediately marked new entries `APPROVED`.
2. **Incomplete Workflow States & Vehicle Types**: `approval_status` only supported `APPROVED` / `REJECTED` (missing `SUBMITTED`, `PENDING_REVIEW`, `MORE_INFORMATION_REQUESTED`, `SUSPENDED`), and `VEHICLE_TYPES` lacked `RAPID_RESPONSE`.
3. **Missing Coordination Metadata & Timeline**: No `base_location`, `contact_details`, `representative_name`, `supporting_info`, or `resource_request_events` timeline existed, nor a staff `respond-info` flow or Hospital staff association endpoint.
4. **Notification Scoping Gap**: `NotificationService.build_scoped_query` did not include `Notification.recipient == user_email` for `Hospital Staff`, preventing unlinked Hospital Staff from receiving registration notifications.
5. **Frontend Gaps**: `AdminPortal`, `AmbulancePortal`, and `HospitalPortal` lacked a unified **Resource Onboarding & Coordination Center**, staff registration request forms, status timelines, and `MORE_INFORMATION_REQUESTED` response workflows.

---

## 2. Files Changed

### Backend
- [backend/app/models/ambulance.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/ambulance.py) — added `base_location`, `contact_details`, `supporting_info`, `registered_by_user_id`.
- [backend/app/models/hospital.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/hospital.py) — added `representative_name`, `supporting_info`.
- [backend/app/models/resource_request_event.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/resource_request_event.py) — new `ResourceRequestEvent` timeline model.
- [backend/app/models/__init__.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/__init__.py) — exported `ResourceRequestEvent`.
- [backend/alembic/versions/0007_m7_resource_onboarding.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0007_m7_resource_onboarding.py) — reversible Alembic migration (`upgrade` & `downgrade`).
- [backend/app/schemas/ambulance.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/ambulance.py) — added `RAPID_RESPONSE`, `RESOURCE_APPROVAL_STATUSES`, `V1AmbulanceOnboardingRequest`, and metadata fields.
- [backend/app/schemas/hospital.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/hospital.py) — added `RESOURCE_APPROVAL_STATUSES`, `V1HospitalOnboardingRequest`, `V1HospitalAssignStaffRequest`, and metadata fields.
- [backend/app/schemas/resource_request.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/resource_request.py) — unified coordination schemas (`ResourceRequestSummaryResponse`, `ResourceRequestDetailResponse`, `ResourceRequestReviewPayload`, `ResourceMoreInfoResponsePayload`, `StaffCandidateResponse`).
- [backend/app/services/fleet_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/fleet_service.py) — added `submit_onboarding_request`, expanded `set_approval_status` across all 6 workflow states while keeping `APPROVED` separate from `AVAILABLE`, added `ResourceRequestEvent` + in-app notifications.
- [backend/app/services/hospital_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/hospital_service.py) — added `submit_onboarding_request`, `assign_staff`, expanded `set_approval_status`, gated `update_capacity` behind `approval_status == "APPROVED"` and `is_active == True`.
- [backend/app/services/resource_request_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/resource_request_service.py) — unified listing, detail timeline, Admin review, staff `respond-info`, and staff candidate lookup.
- [backend/app/services/notification_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/notification_service.py) — added `Notification.recipient == user_email` to `Hospital Staff` query scoping.
- [backend/app/routes/fleet_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/fleet_v1.py) — added `POST /api/v1/ambulances/requests`.
- [backend/app/routes/hospitals_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals_v1.py) — added `POST /api/v1/hospitals/requests` and `POST /api/v1/hospitals/{hospital_id}/assign-staff`.
- [backend/app/routes/resource_requests_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/resource_requests_v1.py) — added `/api/v1/resource-requests` endpoints.
- [backend/app/routes/__init__.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/__init__.py) & [backend/app/main.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py) — mounted `resource_requests_v1_router`.

### Frontend
- [frontend/src/services/operationsService.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/operationsService.js) — added onboarding, coordination, staff assignment, and staff-candidate API methods.
- [frontend/src/components/portal/portalUtils.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/portalUtils.js) — added status badge tones for `SUBMITTED`, `MORE_INFO`, `SUSPENDED`.
- [frontend/src/components/portal/ResourceOnboardingTab.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/ResourceOnboardingTab.jsx) — shared Ambulance & Hospital registration request, approval status, timeline, and `MORE_INFORMATION_REQUESTED` response tab.
- [frontend/src/components/portal/admin/AdminCoordinationPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminCoordinationPanel.jsx) — unified Administrator Resource Onboarding & Coordination Center.
- [frontend/src/components/portal/AdminPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AdminPortal.jsx) — added `Resource Onboarding` tab.
- [frontend/src/components/portal/AmbulancePortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AmbulancePortal.jsx) — added `Registration & Status` tab and approval gate on `Mark Available`.
- [frontend/src/components/portal/HospitalPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/HospitalPortal.jsx) — added `Registration & Status` tab and approval gate on `Publish Confirmed Capacity`.

---

## 3. Database Migrations

- **Backup Created**: `backend/backups/sern.db.pre_resource_onboarding.bak`
- **Migration**: `0007_m7_resource_onboarding` (revises `0006_m6_rate_limit_table`)
  - `upgrade` -> `downgrade 0006_m6_rate_limit_table` -> `upgrade head` verified cleanly on `backend/sern.db`.
  - All existing records (`8` users, `1` ambulance, `6` hospitals) preserved; `PRAGMA integrity_check` = `ok`.

---

## 4. API Changes

- `POST /api/v1/ambulances/requests` (`Ambulance Staff`, `Administrator`) — submits ambulance request (`SUBMITTED`, `is_active=False`, `status="OUT_OF_SERVICE"`).
- `POST /api/v1/hospitals/requests` (`Hospital Staff`, `Administrator`) — submits hospital request (`SUBMITTED`, `is_active=False`, `availability_status="UNKNOWN"`).
- `POST /api/v1/hospitals/{hospital_id}/assign-staff` (`Administrator`) — binds/unbinds authorized `Hospital Staff` user.
- `GET /api/v1/resource-requests` (`Administrator`, `Ambulance Staff`, `Hospital Staff`) — scoped listing with `resource_type` and `approval_status` filters.
- `GET /api/v1/resource-requests/{resource_type}/{resource_id}` — full details + `ResourceRequestEvent` timeline.
- `POST /api/v1/resource-requests/{resource_type}/{resource_id}/review` (`Administrator` only) — transitions to `PENDING_REVIEW`, `MORE_INFORMATION_REQUESTED`, `APPROVED`, `REJECTED`, or `SUSPENDED` (mandatory reason for `REJECTED`, `MORE_INFORMATION_REQUESTED`, `SUSPENDED`).
- `POST /api/v1/resource-requests/{resource_type}/{resource_id}/respond-info` — staff response transitioning `MORE_INFORMATION_REQUESTED` -> `PENDING_REVIEW`.
- `GET /api/v1/resource-requests/staff-candidates` (`Administrator` only) — lists staff accounts for binding.

---

## 5. Security Controls

- **Fail-Closed RBAC**: Only `Administrator` can review, approve, reject, suspend, or assign staff (`403` for `Ambulance Staff`, `Hospital Staff`, `Public Citizen`).
- **Resource Isolation**: Staff users can view/respond only to their own submitted or bound resources.
- **Duplicate & Conflict Guards**: Duplicate registration numbers, unit codes, and hospital codes return `409 Conflict`; active missions/incoming emergencies block rejection/suspension.
- **Separation of Approval & Readiness**: `APPROVED` enables `is_active=True` only; ambulances still require GPS freshness + explicit `AVAILABLE` status before dispatch, and hospitals require explicit live capacity updates after approval.
- **Auditability**: Every submission, info request, info response, approval, rejection, suspension, and staff binding writes an immutable `AuditLog` row and `ResourceRequestEvent` entry.

---

## 6. Test Results

- **Backend (`python -m pytest -q`)**: `127 passed, 1 warning` (includes [test_m7_resource_onboarding_and_simulator.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_resource_onboarding_and_simulator.py) + all M1–M6.1 regression tests).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Build (`npm run build`)**: Passed (`2,343` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`; Alembic head: `0007_m7_resource_onboarding`.

---

## 7. Known Limitations & Remaining Work

- **Notification Channels**: In local development without Twilio/SMTP/FCM keys, notifications are delivered in-app and over WebSocket (`is_simulated=True`) rather than external SMS/email.
- **Remaining Work**: Configure live Twilio/FCM/SMTP gateways and run PostgreSQL staging verification during deployment phases.
