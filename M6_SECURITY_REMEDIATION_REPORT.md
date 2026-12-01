# M6 — SERN 2.0 Critical Security Remediation Report

**Project:** SERN2 (`C:\Users\ISITA\OneDrive\Desktop\SERN2`)  
**Completion Date:** 2026-11-27  
**Scope:** Remediation of M5 critical/high/medium security findings (`S-01` through `S-06` and related legacy safeguards) inside `SERN2` without altering the original `SERN` repository, the `AccidentDetectionML` model/pipeline, existing user accounts, or approved landing/role-portal designs.

---

## 1. Security Finding Disposition Matrix

All findings reported in [M5_FINAL_AUDIT_REPORT.md](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/M5_FINAL_AUDIT_REPORT.md) are classified below:

| Finding ID | M5 Severity | Classification | Summary of Remediation / Current State | Primary Files |
|---|---|---|---|---|
| **S-01** | **HIGH** | **FIXED** | Replaced static-salted single-pass SHA-256 hashing with per-password CSPRNG-salted **Argon2id** (`argon2-cffi>=23.1.0`; `Type.ID`, `time_cost=2`, `memory_cost=19456`, `parallelism=1`, `salt_len=16`). Added backward-compatible verification and transparent automatic Argon2id rehash + DB persistence on successful login across both `/api/auth/login` and `/api/auth/staff-login`. Replaced `404 "sign up first"` on unknown email with uniform `401 "Invalid email or password."` and constant-work dummy verification. | [passwords.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/utils/passwords.py), [auth.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py), [requirements.txt](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/requirements.txt) |
| **S-02** | **HIGH** | **FIXED** | Enforced unit/hospital scoping on legacy `/api/emergencies*` and `/api/notifications*` (sharing `NotificationService.build_scoped_query` with `/api/v1/notifications`). Restricted `POST /api/notifications` and `POST /api/emergencies/{id}/assign-hospital` to `Administrator` only (enforcing non-terminal emergency and non-`CLOSED` hospital checks, resetting `hospital_acceptance_status` to `"PENDING_ACCEPTANCE"`). Retired `POST /api/emergencies/{id}/complete` (`410 Gone`) and blocked `PATCH /api/emergencies/{id}/status` `COMPLETED` transitions (`409 Conflict`) and non-admin `CANCELLED` (`403`). Restricted legacy `/api/hospitals*` to `Administrator` and own `Hospital Staff`. | [emergencies.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/emergencies.py), [emergency_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/emergency_service.py), [notifications.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/notifications.py), [notification_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/notification_service.py), [hospitals.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals.py) |
| **S-03** | **HIGH** | **FIXED** | Removed fail-open `if bound_id is not None or cred_id:` conditional blocks in `_assert_ambulance_access` and `_assert_hospital_access`. Unbound staff accounts now fail closed (`403 Forbidden` on detail/mutation endpoints, `[]` on list endpoints). Removed `Hospital Staff` access from legacy `/api/ambulances*` and `Ambulance Staff` from legacy `/api/hospitals*`. Restricted ambulance `/telemetry` status transitions to active assignments (`EN_ROUTE`, `AT_SCENE`, `TRANSPORTING`, `AT_HOSPITAL`) and active approved units only. | [ambulances.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ambulances.py), [hospitals.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals.py) |
| **S-04** | **HIGH** | **PARTIALLY FIXED** | **WebSocket broadcast isolation is completely fixed**: `ConnectionManager` now validates live `User.is_active` state and enforces per-connection backend authorization (`role`, `sub`, `ambulance_id`, `hospital_id`, `email`) before every send across all event types, redacts `reporter_email`/`reporter_name` for non-admin operational views, fails closed on unknown event types, and disconnects deactivated users cleanly. **Residual sub-item intentionally retained**: `/api/ws?token=...` query-string token support remains active alongside `Authorization: Bearer ...` headers for standard browser `WebSocket` compatibility without altering the existing frontend `useOperationsSocket.js` flow (short-lived single-use WS tickets can replace query JWTs prior to public production deployment). | [websocket_manager.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/websocket_manager.py), [ws.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ws.py), [handover_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/handover_service.py), [fleet_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/fleet_service.py), [hospital_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/hospital_service.py), [assignment_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/assignment_service.py) |
| **S-05** | **HIGH** | **FIXED** | Implemented configurable rate limiting returning `HTTP 429 Too Many Requests` with `Retry-After` and `X-RateLimit-*` headers across citizen `/register`, `/login` (IP + per-account), `/staff-login` (IP + per-account), incident submission, evidence uploads/more-info, Overpass OSM refresh, report CSV/PDF exports, and ML advisory. Added reversible Alembic migration `0006_m6_rate_limit_table` creating `rate_limit_entries` for shared multi-worker SQL rate limiting (`RATE_LIMIT_BACKEND="database"` default), plus `redis` and `memory` backend options. | [rate_limiter.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/rate_limiter.py), [rate_limit.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/rate_limit.py), [0006_m6_rate_limit_table.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0006_m6_rate_limit_table.py), [config.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py), [incidents.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/incidents.py), [routing_v1.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/routing_v1.py), [reports_v1.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/reports_v1.py), [ml_advisory.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ml_advisory.py) |
| **S-06** | **MEDIUM** | **FIXED** | Permanently blocked legacy `auto_dispatch=True` (`409 Conflict`) and disabled `AUTO_DISPATCH_ON_VALIDATION` in `AccidentService.validate_accident`. Retired `POST /api/emergencies/{id}/dispatch`, `POST /api/routing/{id}/mock`, and `POST /api/accidents/reset` with `410 Gone`; removed silent mock-route creation from `GET /api/routing/{id}` (`404 Not Found` when absent) and added emergency ownership checks. Restricted `/api/accidents` list/detail to `Administrator` only. Removed fictional `"Traffic Controller"` role across `/api/traffic/*`, restricted preemption/congestion/recalculate/reset mutations to `Administrator`, enforced unit ownership on `/corridors/{id}/evaluate-signals`, and removed hardcoded coordinate fallbacks in `/recalculate`. | [accident_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/accident_service.py), [accidents.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/accidents.py), [routing.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/routing.py), [traffic.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/traffic.py), [dispatch_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/dispatch_service.py) |
| **S-07** | **MEDIUM** | **DEFERRED** | Local dev defaults (`DEBUG=True`, `CORS_ORIGINS=["*"]`, `JWT_REQUIRE_CONFIGURED=False`) remain unchanged for local Vite development. Production deployment must still override `.env` with `APP_ENV=production`, `DEBUG=False`, `JWT_REQUIRE_CONFIGURED=True`, explicit `CORS_ORIGINS`, strong `JWT_SECRET`, and `DEMO_STAFF_LOGIN_ENABLED=False`. | [config.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py) |
| **S-08** | **MEDIUM** | **DEFERRED** | `AuditLog` ORM-level immutability (`before_update` / `before_delete`) remains active and HTTP mutation endpoints remain absent. Database-level `BEFORE UPDATE`/`BEFORE DELETE` triggers and `REVOKE` permissions remain a deployment hardening item for PostgreSQL rollout. | [audit_log.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/audit_log.py) |
| **S-09** | **MEDIUM** | **DEFERRED** | Frontend `localStorage` JWT storage was intentionally left untouched per the rule preserving the existing frontend architecture/portals. Deactivated database users (`is_active=False`) continue to be rejected on both REST endpoints and WebSocket connections. | [AuthContext.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/context/AuthContext.jsx) |
| **S-10** | **LOW** | **FIXED** | Retiring `POST /api/accidents/reset` with `410 Gone` eliminates the uncleaned media-file / operational-data wipe vector reported in M5. | [accidents.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/accidents.py) |

---

## 2. Database Backup, Migration & Dependency Summary

- **Pre-M6 Database Backup**: Created verified backup [sern.db.pre_m6.bak](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/backups/sern.db.pre_m6.bak) (`274,432` bytes) prior to running migration `0006`.
- **Reversible Schema Migration**: Applied `0006_m6_rate_limit_table` cleanly on live `backend/sern.db` and verified upgrade/downgrade round-trip (`upgrade head -> downgrade 0005 -> upgrade 0006`) on an isolated temporary SQLite database.
- **Preserved Production/Dev Data (`backend/sern.db`)**:
  - `PRAGMA integrity_check`: `ok`
  - `alembic_version`: `0006_m6_rate_limit_table`
  - Preserved counts: `8` user accounts (all existing legacy SHA-256 hashes preserved intact without forced resets; each transparently upgrades to Argon2id on next login), `6` hospitals, `1` ambulance.
- **New Dependency (`argon2-cffi>=23.1.0`)**: Added cleanly to [requirements.txt](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/requirements.txt) because Python's standard library does not include an Argon2id implementation (`argon2-cffi` provides memory-hard RFC 9106 Argon2id with CSPRNG per-password salts). Rate limiting was implemented cleanly using SQLAlchemy + `rate_limit_entries` without introducing external Python rate-limiter packages.
- **Multi-Worker & Local Dev Rate-Limiting Architecture**:
  - By default (`RATE_LIMIT_BACKEND="database"`), counters are persisted via atomic SQL `ON CONFLICT ... DO UPDATE` in `rate_limit_entries` so limits are shared across multiple Uvicorn/Gunicorn worker processes on PostgreSQL or shared SQLite without needing Redis.
  - Optional `RATE_LIMIT_BACKEND="redis"` (with `RATE_LIMIT_REDIS_URL`) supports Redis clusters when `redis` is deployed, and `RATE_LIMIT_BACKEND="memory"` provides an in-process thread-safe fallback.
  - Note: under SQLite high write concurrency, migrating the API database to PostgreSQL is recommended alongside `RATE_LIMIT_BACKEND="database"` or `"redis"` in production.
- **ML Model Preservation**: Verified `AccidentDetectionML/models/accident_detection_final.pkl` (`40,465,509` bytes) and inference module files remain unmodified.

---

## 3. Legacy Route Hardening & Updated Tests Notice

Per M6 rules, no security check was weakened to accommodate outdated Phase 1 test assumptions. Seven existing Phase 1/M1 test files that explicitly asserted retired/insecure behaviors (`auto_dispatch=True`, `/api/emergencies/*/dispatch`, `/api/emergencies/*/complete`, `/api/accidents/reset`, `/api/routing/*/mock`, `404 "sign up first"` enumeration, or spoofed telemetry transitions on unassigned units) were updated to assert the hardened HTTP responses (`410 Gone`, `409 Conflict`, `401 Unauthorized`) and validate the safe M2–M4 `/api/v1/*` operational flows instead:

- [test_accidents.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_accidents.py)
- [test_ambulances.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_ambulances.py)
- [test_auth_and_reset.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_auth_and_reset.py)
- [test_dispatch.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_dispatch.py)
- [test_emergencies.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_emergencies.py)
- [test_routing.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_routing.py)
- [test_m1_security_and_audit.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m1_security_and_audit.py)

Dedicated M6 security verification was added in [test_m6_security_remediation.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m6_security_remediation.py).

---

## 4. Verification Summary

All automated checks passed after the final code/test edits:

1. **Full Backend Suite (`Set-Location backend; python -m pytest tests -v --tb=short`)**:
   - **Result**: **`123 passed`**, `0 failed`, `0 skipped` (`274 warnings` from Starlette/SQLite adapters) in `124.86s`.
   - Includes all M1–M4 functional/security tests, updated Phase 1 regression tests, and all 5 comprehensive M6 security tests (`S-01` through `S-06` + Alembic `0006` round-trip).
2. **Frontend Lint (`Set-Location frontend; npm run lint -- --max-warnings=0`)**:
   - **Result**: Passed with exit code `0` (`0` errors, `0` warnings).
3. **Frontend Production Build (`npm run build`)**:
   - **Result**: Passed with exit code `0` (`2,340 modules transformed`, `dist/index.html`, `dist/assets/index-CHNHUR1f.css`, `dist/assets/index-BKwjzfTm.js` built in `57.26s`).
4. **Live SQLite Database Check (`backend/sern.db`)**:
   - `PRAGMA integrity_check`: `ok`
   - `alembic_version`: `0006_m6_rate_limit_table`
   - `rate_limit_entries` table: `True`
   - Preserved DB records: `8` users (legacy hashes preserved for upgrade-on-login), `6` hospitals, `1` ambulance.
