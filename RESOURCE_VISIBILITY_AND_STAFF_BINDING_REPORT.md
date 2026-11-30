# SERN 2.0 — Resource Visibility, Staff Binding & Operational Status Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Part E — Existing Database Audit (`backend/sern.db`)

All existing records were preserved intact without fabricating operational capacity or GPS coordinates:

### Hospitals (`7` records, all `APPROVED`, `is_active=True`)
| ID | Code | Name | Approval | Operational Availability | Capacity Reported | Bound Staff User |
|---|---|---|---|---|---|---|
| `1` | `HOSP-BLR-01` | SPARSH Hospital RR Nagar | `APPROVED` | `UNKNOWN` | `None` (`0/0` beds) | Unassigned (`None`) |
| `2` | `HOSP-BLR-02` | Victoria Hospital & Trauma Care | `APPROVED` | `UNKNOWN` | `None` (`0/0` beds) | Unassigned (`None`) |
| `3` | `HOSP-BLR-03` | Apollo Hospitals Bannerghatta | `APPROVED` | `UNKNOWN` | `None` (`0/0` beds) | Unassigned (`None`) |
| `4` | `HOSP-BLR-04` | Manipal Hospital Whitefield | `APPROVED` | `UNKNOWN` | `None` (`0/0` beds) | Unassigned (`None`) |
| `5` | `HOSP-BLR-05` | Bowring & Lady Curzon Hospital | `APPROVED` | `UNKNOWN` | `None` (`0/0` beds) | Unassigned (`None`) |
| `6` | `HOSP-BLR-06` | Fortis Hospital Cunningham | `APPROVED` | `UNKNOWN` | `None` (`0/0` beds) | Unassigned (`None`) |
| `7` | `HOSP-BLR-07` | Apollo Hospital | `APPROVED` | `LIMITED` | `2026-11-29 11:28:15` (`15/24` beds) | User `#11` (`hosp@sern.com`) |

### Ambulances (`3` records, all `APPROVED`, `is_active=True`)
| ID | Code | Registration | Type | Approval | Operational Status | GPS Freshness | Bound Staff User |
|---|---|---|---|---|---|---|---|
| `1` | `AMB-001` | `KA01AB1234` | `ALS` | `APPROVED` | `AT_SCENE` | `None` (`UNREPORTED`) | Unassigned (`None`) |
| `2` | `AMB-002` | `KA-01-AE-8879` | `ALS` | `APPROVED` | `AT_HOSPITAL` | `None` (`UNREPORTED`) | User `#10` (`ambu@sern.com`) |
| `3` | `AMB-003` | `KA-02-RQ-8769` | `RAPID_RESPONSE` | `APPROVED` | `OUT_OF_SERVICE` | `None` (`UNREPORTED`) | Unassigned (`None`) |

### Staff Accounts (`6` non-citizen records)
- `#1`, `#2`, `#3` (`paramedic_*@sern.gov.in`): `Ambulance Staff`, unbound (`ambulance_id=None`).
- `#9` (`admin@sern.com`): `Administrator` (`ADMIN01`).
- `#10` (`ambu@sern.com`): `Ambulance Staff`, bound to `ambulance_id=2` (`AMB-002`).
- `#11` (`hosp@sern.com`): `Hospital Staff`, bound to `hospital_id=7` (`HOSP-BLR-07`).

*Why `UNKNOWN` / `UNREPORTED` appeared*: Seeded hospitals (`1–6`) and ambulances (`1–3`) were approved for registration without fabricated bed counts or fake GPS timestamps, demonstrating the intentional separation between registration approval (`APPROVED`) and live operational readiness.

---

## 2. Implemented Changes

### Part A — Hospital Portal (`Approved Hospital Network`)
- **Backend**: Added `V1HospitalNetworkItem` & `V1HospitalNetworkListResponse` ([hospital.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/hospital.py)), `HospitalService.list_approved_network()` ([hospital_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/hospital_service.py)), and `GET /api/v1/hospitals/network` ([hospitals_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals_v1.py)).
  - Returns only `APPROVED` and `is_active` hospitals, **omitting** private staff fields (`registered_by_user_id`, representative/approval notes).
  - Cross-hospital edits (`PATCH /api/v1/hospitals/{id}/capacity`, `GET /api/v1/hospitals/{id}`) remain strictly rejected with `403 Forbidden`.
- **Frontend**: Added **Approved Hospital Network** tab in [HospitalPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/HospitalPortal.jsx) displaying all other approved hospitals read-only with facilities, approval, operational availability, and confirmed vs. `UNREPORTED` / `STALE` capacity badges.

### Part B — Ambulance Portal (`Approved Ambulance Fleet`)
- **Backend**: Added `V1AmbulanceFleetItem` & `V1AmbulanceFleetListResponse` ([ambulance.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/ambulance.py)), `FleetService.list_approved_fleet()` ([fleet_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/fleet_service.py)), and `GET /api/v1/ambulances/fleet` ([fleet_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/fleet_v1.py)).
  - Returns only `APPROVED` and `is_active` ambulances, **omitting** private staff/contact fields.
  - Cross-unit edits (`PATCH /status`, `PATCH /location`, `GET /{id}`) remain strictly rejected with `403 Forbidden`.
- **Frontend**: Added **Approved Ambulance Fleet** tab in [AmbulancePortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AmbulancePortal.jsx) displaying all other approved units read-only with unit code, vehicle type, approval status, operational status (`AVAILABLE`, `ASSIGNED`, `EN_ROUTE`, `AT_SCENE`, `AT_HOSPITAL`, `OUT_OF_SERVICE`, etc.), and GPS freshness.

### Part C — Administrator Staff Binding & Safe Reassignment
- Added `reassign: bool = False` to `V1AmbulanceAssignStaffRequest` and `V1HospitalAssignStaffRequest`.
- Updated `FleetService.assign_staff()` and `HospitalService.assign_staff()` to:
  - Require `approval_status == "APPROVED"` before binding operational staff.
  - Reject conflicting bindings with `409 Conflict` unless `reassign=True`.
  - Block reassignment if the existing unit/hospital has an active emergency/assignment.
  - Cleanly clear the old resource's staff FK on reassignment, update `User.ambulance_id`/`hospital_id` & `credential_id`, record `AMBULANCE_STAFF_REASSIGNED` / `HOSPITAL_STAFF_REASSIGNED` in `AuditLog`, and send in-app notifications (`RESOURCE_STAFF_BOUND` / `RESOURCE_STAFF_UNBOUND`) to affected staff.
- Updated [AdminCoordinationPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminCoordinationPanel.jsx) with `[Unassigned]` vs `[Bound to #...]` labels and a **Reassign** checkbox, and updated [AdminFleetHospitalPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminFleetHospitalPanel.jsx) to show **Assigned Staff** / **Staff Binding** status on every row.

### Part D — Operational Status Presentation
- Added `STATUS_EXPLANATIONS` and `getStatusExplanation()` in [portalUtils.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/portalUtils.js) and created [OperationalStatusLegend.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/OperationalStatusLegend.jsx), mounted across `HospitalPortal`, `AmbulancePortal`, and `AdminFleetHospitalPanel`.

---

## 3. Verification Results

- **Backend (`python -m pytest -q`)**: `129 passed, 1 warning` (including `test_part_c_readonly_directories_isolation_and_staff_reassignment` in [test_m7_resource_onboarding_and_simulator.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_resource_onboarding_and_simulator.py) + all M1–M7 regression tests).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Production Build (`npm run build`)**: Passed (`2,345` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`; Alembic head: `0007_m7_resource_onboarding (head)`.
