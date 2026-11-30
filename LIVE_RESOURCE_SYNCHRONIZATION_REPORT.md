# SERN 2.0 — Live Resource Data Synchronization Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Root Cause Analysis

1. **Cross-Portal Directory Role Restrictions**:
   - `GET /api/v1/hospitals/network` only permitted `Administrator` and `Hospital Staff` (blocking `Ambulance Staff` with `403`).
   - `GET /api/v1/ambulances/fleet` only permitted `Administrator` and `Ambulance Staff` (blocking `Hospital Staff` with `403`).
2. **Real-Time WebSocket Synchronization Gap**:
   - `HOSPITAL_CAPACITY_UPDATED`, `AMBULANCE_STATUS_UPDATED`, and `AMBULANCE_LOCATION_UPDATED` are intentionally scoped only to the owning unit/hospital and Administrators to protect private unit/hospital snapshots.
   - As a result, other connected `Hospital Staff` and `Ambulance Staff` portals did not receive a sanitized notification when another approved resource updated capacity, status, or GPS, and had no fallback periodic polling when WebSocket was disconnected.
3. **Missing Fleet `last_updated` Timestamp**:
   - `V1AmbulanceFleetItem` included `last_location_at` but omitted `last_updated` for status-only transitions.

---

## 2. Files Changed

### Backend
- [backend/app/schemas/ambulance.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/ambulance.py) — added `last_updated: datetime` to `V1AmbulanceFleetItem`.
- [backend/app/routes/hospitals_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals_v1.py) — enabled `GET /api/v1/hospitals/network` for `Administrator`, `Hospital Staff`, and `Ambulance Staff`.
- [backend/app/routes/fleet_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/fleet_v1.py) — enabled `GET /api/v1/ambulances/fleet` for `Administrator`, `Ambulance Staff`, and `Hospital Staff`.
- [backend/app/services/websocket_manager.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/websocket_manager.py) — authorized sanitized `HOSPITAL_DIRECTORY_UPDATED` and `FLEET_DIRECTORY_UPDATED` events for `Hospital Staff` and `Ambulance Staff` (while keeping `Public Citizen` blocked and keeping `HOSPITAL_CAPACITY_UPDATED` / `AMBULANCE_*_UPDATED` strictly owner/Admin-scoped).
- [backend/app/services/hospital_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/hospital_service.py) — broadcast sanitized `HOSPITAL_DIRECTORY_UPDATED` (`hospital_id`, `hospital_code`, `availability_status`, `capacity_updated_at`) on capacity publication and approval changes.
- [backend/app/services/fleet_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/fleet_service.py) — included `last_updated` in `list_approved_fleet()` and broadcast sanitized `FLEET_DIRECTORY_UPDATED` (`ambulance_id`, `ambulance_code`, `status`, `location_freshness`, `last_location_at` / `last_updated`) on status, GPS, and approval changes.

### Frontend
- [frontend/src/components/portal/ReadOnlyHospitalNetworkTable.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/ReadOnlyHospitalNetworkTable.jsx) — shared live read-only **Approved Hospital Network** table showing General/ICU/Trauma beds, availability status, `capacity_freshness` (`UNREPORTED` / `STALE` / `CURRENT`), and `capacity_updated_at` timestamp.
- [frontend/src/components/portal/ReadOnlyAmbulanceFleetTable.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/ReadOnlyAmbulanceFleetTable.jsx) — shared live read-only **Approved Ambulance Fleet** table showing unit status, `location_freshness` (`UNREPORTED` / `STALE` / `CURRENT`), `last_location_at`, and `last_updated`.
- [frontend/src/components/portal/HospitalPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/HospitalPortal.jsx) — fetches both `Approved Hospital Network` and `Approved Ambulance Fleet`, refreshes automatically on WebSocket events, and falls back to 15-second polling when `socketStatus !== 'connected'`.
- [frontend/src/components/portal/AmbulancePortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AmbulancePortal.jsx) — fetches both `Approved Ambulance Fleet` and `Approved Hospital Network`, refreshes automatically on WebSocket events, and falls back to 15-second polling when `socketStatus !== 'connected'`.

### Tests
- [backend/tests/test_m7_resource_onboarding_and_simulator.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_resource_onboarding_and_simulator.py) — added `test_part_g_live_directory_sync_cross_portal_staleness_and_ws_isolation`.
- [backend/tests/test_m6_security_remediation.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m6_security_remediation.py) — updated `test_s04_websocket_per_connection_isolation_and_deactivation` to verify `HOSPITAL_CAPACITY_UPDATED` never leaks to other staff while allowing only sanitized `HOSPITAL_DIRECTORY_UPDATED` (and zero events for citizens).

---

## 3. Verification Results

- **Backend (`python -m pytest -q`)**: `130 passed, 1 warning` (including live hospital capacity sync, ambulance GPS/status sync, cross-portal `403` enforcement, staleness detection, WebSocket authorization, and all M1–M7 regression tests).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Build (`npm run build`)**: Passed (`2,348` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`.
- **Alembic Head (`python -m alembic current`)**: `0007_m7_resource_onboarding (head)`.

---

## 4. Limitations

- Existing seeded records in `backend/sern.db` that have never published live capacity or GPS continue to show `UNKNOWN` / `UNREPORTED` until their owning staff submits real updates (no fabricated defaults are seeded).
- Restart the local `uvicorn` backend server so connected browsers receive the updated WebSocket directory events and cross-portal directory routes.
