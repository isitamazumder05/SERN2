# SERN 2.0 — Hospital Network Completion & Operational Data Synchronization Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Database Audit Findings (`backend/sern.db`)

All existing records were preserved intact without fabricating operational capacity or silently reassigning staff:

### Approved Active Hospitals (`7` records)
| ID | Hospital Code | Name | Approval | Operational Availability | Capacity Updated | Bound Staff Account |
|---|---|---|---|---|---|---|
| `1` | `HOSP-BLR-01` | SPARSH Hospital RR Nagar | `APPROVED` | `UNKNOWN` | `None` (`UNREPORTED`) | **Missing** (`None`) |
| `2` | `HOSP-BLR-02` | Victoria Hospital & Trauma Care | `APPROVED` | `UNKNOWN` | `None` (`UNREPORTED`) | **Missing** (`None`) |
| `3` | `HOSP-BLR-03` | Apollo Hospitals Bannerghatta | `APPROVED` | `UNKNOWN` | `None` (`UNREPORTED`) | **Missing** (`None`) |
| `4` | `HOSP-BLR-04` | Manipal Hospital Whitefield | `APPROVED` | `UNKNOWN` | `None` (`UNREPORTED`) | **Missing** (`None`) |
| `5` | `HOSP-BLR-05` | Bowring & Lady Curzon Hospital | `APPROVED` | `UNKNOWN` | `None` (`UNREPORTED`) | **Missing** (`None`) |
| `6` | `HOSP-BLR-06` | Fortis Hospital Cunningham | `APPROVED` | `UNKNOWN` | `None` (`UNREPORTED`) | **Missing** (`None`) |
| `7` | `HOSP-BLR-07` | Apollo Hospital | `APPROVED` | `LIMITED` | `2026-11-29 11:28:15` (`15/24` beds) | User `#11` (`hosp@sern.com`) |

### Hospital-to-Staff Mapping & Missing Bindings
- **Bound**: `HOSP-BLR-07` (`Apollo Hospital`) is bound to Hospital Staff account `#11` (`hosp@sern.com`).
- **Missing Staff Bindings**: `HOSP-BLR-01` through `HOSP-BLR-06` (`6` seeded hospitals) currently have no assigned `Hospital Staff` user (`registered_by_user_id = None`), and no conflicting/duplicate hospital-staff bindings exist.
- **Staff Account Creation Note**: SERN2 provides `POST /api/v1/hospitals/{hospital_id}/assign-staff` and `GET /api/v1/resource-requests/staff-candidates` to bind/reassign existing `Hospital Staff` accounts, while new staff user creation itself is performed via local demo login or administrative DB provisioning rather than a public registration endpoint.

---

## 2. Files Changed

- [frontend/src/components/portal/HospitalPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/HospitalPortal.jsx) — removed the `!h.is_own_hospital` filter so **Approved Hospital Network** includes **all** approved active hospitals (including the currently logged-in hospital), and wired `loading` and `error` states to the directory table.
- [frontend/src/components/portal/ReadOnlyHospitalNetworkTable.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/ReadOnlyHospitalNetworkTable.jsx) — visually highlights the logged-in hospital row with a `YOUR HOSPITAL` badge while remaining strictly read-only, displays `loading`, `error`, `empty`, `UNREPORTED`, `STALE`, and `CURRENT` states alongside General/ICU/Trauma beds and timestamps.
- [frontend/src/components/portal/admin/AdminFleetHospitalPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminFleetHospitalPanel.jsx) — added a `Missing Staff Binding` counter badge in the Hospital Network card header so Administrators can spot unbound hospitals immediately.
- [backend/tests/test_m7_resource_onboarding_and_simulator.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_resource_onboarding_and_simulator.py) — extended `test_part_g_live_directory_sync_cross_portal_staleness_and_ws_isolation` to assert that `GET /api/v1/hospitals/network` returns all approved hospitals (including `is_own_hospital: true`), each hospital updates only its own capacity (`403` cross-hospital), and `HospitalCapacityHistory` + `AuditLog` snapshots are recorded.

---

## 3. API, Synchronization & Security Behavior

- **`GET /api/v1/hospitals/network`**: Returns all `APPROVED` and `is_active` hospitals (`is_own_hospital: true` for the caller's hospital) with `hospital_code`, `name`, `address`, `facilities`, `approval_status`, `availability_status`, General/ICU/Trauma counts, `capacity_updated_at`, `capacity_freshness`, and `is_capacity_stale`, while omitting private staff fields.
- **Ownership & Live Sync**: Only the owning `Hospital Staff` (or `Administrator`) can call `PATCH /api/v1/hospitals/{id}/capacity`, which persists `HospitalCapacityHistory`, writes `AuditLog` (`HOSPITAL_CAPACITY_UPDATED`), broadcasts `HOSPITAL_CAPACITY_UPDATED` (owner/Admin) and sanitized `HOSPITAL_DIRECTORY_UPDATED` (Admin + connected Hospital/Ambulance Staff), with 15-second polling fallback when WebSocket is disconnected.

---

## 4. Verification Results

- **Backend (`python -m pytest -q`)**: `130 passed, 1 warning` (all M1–M7, M6.1 WebSocket isolation, and Hospital Network sync/ownership tests passing).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Production Build (`npm run build`)**: Passed (`2,348` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`.
- **Alembic Head (`python -m alembic current`)**: `0007_m7_resource_onboarding (head)`.

---

## 5. Remaining Manual Setup Required

- To test live capacity updates across multiple hospitals (`HOSP-BLR-01`..`HOSP-BLR-06`), provision or assign `Hospital Staff` accounts to those hospitals via Administrator binding (`POST /api/v1/hospitals/{id}/assign-staff` / **Resource Onboarding** tab) and restart the local `uvicorn` server if not already restarted after backend updates.
