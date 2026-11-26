# SERN 2.0 — Backend & ML Salvage Audit Report (Phase 1)

> [!IMPORTANT]
> **Audit Scope & Preservation Compliance:** This audit was performed strictly **read-only** against branch `feat/analytics-charts` at merge commit `cbf725e` (which includes `origin/main` backend and frontend). No repository files were modified, no packages were installed, no real emails were sent, no production database or deployed endpoint was modified, and [sern.db](file:///C:/Users/ISITA/desktop/SERN/backend/sern.db) remained untouched (`git status --short` clean).
>
> **Do not proceed to Phase 2 until you review and approve this report and the open decisions listed at the bottom.**

---

## Executive Verification Summary

| Verification Check | Observed Result | Classification / Notes |
|---|---|---|
| ML artifact present & loadable | **PASS** — [accident_detection_final.pkl](file:///C:/Users/ISITA/desktop/SERN/AccidentDetectionML/models/accident_detection_final.pkl) (`40,465,509` bytes) loaded cleanly via `AccidentPredictor()` | **REUSE** (`dill` required in env alongside `scikit-learn==1.6.1`) |
| Feature extraction & inference | **PASS** — 29 features extracted `(1, 29)`; crash test prob `0.4372 >= 0.3357` (`True`), normal prob `0.1199` (`False`); invalid payloads raise `ValueError` | **REUSE**; keep `ml_module/` + model artifact together |
| FastAPI startup & DB init | **PASS** — `TestClient(app)` against isolated scratch SQLite ran `Base.metadata.create_all` and seeded 7 ambulances + 6 hospitals; `GET /api/health` returned `200` (`ml_model_loaded: True`) | **REPAIR** (replace `create_all` with Alembic migrations; move off runtime seeding hacks) |
| Existing backend test suite | **47 passed in 11.25s** (`python -m pytest backend/tests -v`, isolated SQLite `DATABASE_URL` scratch DB) | **MISLEADING COVERAGE** — skips `/api/traffic/corridors` (500 crash) and tests intentional auth bypass patterns |
| Registration & login (backend) | **INSECURE** — accepts empty `credential_id` on `Administrator` (`201 Created`); uses static-salt SHA-256; ignores `role` mismatch on login | **REBUILD** |
| Email / OTP / password reset | **BROKEN FOR PROD** — leaks raw `otp` in JSON response; in-memory cache; SMTP absent in `render.yaml`; frontend `ForgotPasswordPage` only triggers `alert(...)`; no email verification | **REBUILD** |
| Backend RBAC enforcement | **BROKEN (CRITICAL BYPASS)** — `require_roles` returns `None` instead of `401` on missing/invalid tokens; most mutating routes have zero auth dependency | **REBUILD** |
| Core accident & dispatch flows | **WORKING BUT UNPROTECTED** — ML detection, duplicate-emergency guard, atomic ambulance lock, Dijkstra route selection, and lifecycle transitions work cleanly | **REPAIR** |
| Traffic corridors endpoint | **BROKEN (`500` crash)** — `GET /api/traffic/corridors` calls nonexistent `TrafficService.get_active_corridors()` | **REPAIR** / **REBUILD** |

---

## 1. Repository Structure

Repository root at [C:\Users\ISITA\desktop\SERN](file:///C:/Users/ISITA/desktop/SERN):

```text
SERN/
├── AccidentDetectionML/                 # Standalone binary crash detection ML package
│   ├── documentation/
│   │   ├── ML_DOCUMENTATION.md          # Model spec, 29 features, limitations
│   │   └── evaluation_report.json       # VZCrash held-out test metrics
│   ├── ml_module/
│   │   ├── __init__.py
│   │   ├── feature_extraction.py        # 29 statistical features & input validation
│   │   └── predictor.py                 # AccidentPredictor loading .pkl via joblib
│   ├── models/
│   │   └── accident_detection_final.pkl # ~40.47 MB scikit-learn 1.6.1 Random Forest artifact
│   └── requirements.txt
├── backend/                             # FastAPI backend application
│   ├── app/
│   │   ├── config.py                    # Pydantic BaseSettings (.env + PG/SQLite assembly)
│   │   ├── main.py                      # Lifespan (create_all + seed), CORS, 10 routers
│   │   ├── database/
│   │   │   ├── base.py                  # declarative_base()
│   │   │   ├── connection.py            # SQLAlchemy engine & SessionLocal
│   │   │   └── seed.py                  # Default Bengaluru fleet (7) & hospitals (6)
│   │   ├── models/                      # 8 SQLAlchemy ORM models (no Alembic migrations)
│   │   ├── routes/                      # 10 API routers (+ root/prefix WebSocket)
│   │   ├── schemas/                     # 6 Pydantic schema modules (no user/auth schemas module)
│   │   ├── services/                    # ML, spatial, dispatch, emergency, accident, traffic, OTP, WS
│   │   └── utils/                       # haversine_distance, utc_now
│   ├── tests/                           # conftest.py + 12 pytest modules (47 tests total)
│   ├── Dockerfile
│   ├── README.md
│   ├── requirements.txt
│   └── sern.db                          # Local SQLite database (gitignored, untouched)
├── frontend/                            # Existing React 19 + Vite + Leaflet SPA (preserve untouched)
│   ├── src/
│   │   ├── services/api.js & auth.js
│   │   ├── components/                  # Map, route comparison, modals, notifications drawer
│   │   └── *Page.jsx / *Page.css        # Landing, Login, Register, ForgotPassword, Profile, Analytics, Reports, Traffic
│   ├── Dockerfile & nginx.conf
│   ├── package.json & package-lock.json # Out of sync (legacy issue)
│   └── vercel.json
├── .env.example
├── .gitignore
├── docker-compose.yml                   # Postgres/PostGIS, Redis (unused by app), Backend, Frontend
├── package.json & vite.config.js        # Root workspace dev scripts
├── render.yaml                          # Render free-tier web service using SQLite
└── run-backend.ps1 / run-frontend.ps1 / start-all.ps1
```

---

## 2. Reusable ML Components and Their Dependencies

### Classification Summary

| Component | Path | Status | Classification | Rationale |
|---|---|---|---|---|
| Trained Random Forest model | [accident_detection_final.pkl](file:///C:/Users/ISITA/desktop/SERN/AccidentDetectionML/models/accident_detection_final.pkl) | Verified working | **REUSE** | Loads cleanly with `scikit-learn==1.6.1`, `joblib==1.6.0`, and `dill==0.4.1`; threshold `0.33567089961170193`. |
| Feature extractor | [feature_extraction.py](file:///C:/Users/ISITA/desktop/SERN/AccidentDetectionML/ml_module/feature_extraction.py) | Verified working | **REUSE** | Deterministic 29-feature extraction (`FEATURE_COLUMNS`) with strict shape/finite validation on `gsensor`, `gyro`, and `gps_speed`. |
| Predictor class | [predictor.py](file:///C:/Users/ISITA/desktop/SERN/AccidentDetectionML/ml_module/predictor.py) | Verified working | **REPAIR** (minor) | Works directly (`AccidentPredictor()`), checks exact feature column ordering. Should accept optional `model_path` constructor argument so config overrides (`settings.ML_MODEL_PATH`) actually take effect instead of hardcoded `BASE_DIR / "models"`. |
| ML adapter service | [ml_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/ml_service.py) | Verified working | **REPAIR** | Enforces fail-closed `MLServiceError` instead of guessing collisions; needs cleaner package import (not mutating `sys.path` via fragile `parents[3]` path resolution) and should honor `settings.ML_MODEL_PATH`. |
| ML documentation & eval | [ML_DOCUMENTATION.md](file:///C:/Users/ISITA/desktop/SERN/AccidentDetectionML/documentation/ML_DOCUMENTATION.md) | Accurate | **REUSE** | Explicitly documents VZCrash benchmark (`96.68%` acc, `97.32%` recall, `85.62%` prec, `99.48%` ROC-AUC) and states model does **not** predict injury severity. |
| ML package dependencies | [AccidentDetectionML/requirements.txt](file:///C:/Users/ISITA/desktop/SERN/AccidentDetectionML/requirements.txt) | Incomplete | **REPAIR** | Pins `numpy==2.4.6`, `pandas==2.2.3`, `scikit-learn==1.6.1`, `joblib==1.6.0`, **omitting `dill`** (`backend/requirements.txt` includes `dill>=0.3.8`). Must keep `scikit-learn==1.6.1` exact pin for pickle compatibility. |

### Critical Packaging Defect Found

- In [backend/Dockerfile](file:///C:/Users/ISITA/desktop/SERN/backend/Dockerfile#L18-L20), line 19 copies only `AccidentDetectionML/models`, omitting `AccidentDetectionML/ml_module`. Because [ml_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/ml_service.py#L39) executes `from ml_module.predictor import AccidentPredictor`, Docker container builds will fail ML initialization cleanly into degraded mode (`is_available == False`) unless `AccidentDetectionML/ml_module` is copied or packaged cleanly.

---

## 3. Reusable Backend Components and Their Dependencies

### Classification Matrix (Every Backend Module)

| Component | Path | Classification | Justification |
|---|---|---|---|
| Config management | [config.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/config.py) | **REPAIR** | Clean Pydantic `Settings`, PG/SQLite switching, CORS list parsing. Missing `JWT_SECRET`, `JWT_EXPIRE_MINUTES`, `REFRESH_SECRET`, `REDIS_URL`, `FRONTEND_URL`, `ADMIN_REGISTRATION_CODE`, and transactional email provider API keys. |
| App bootstrap & lifespan | [main.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/main.py) | **REPAIR** | Router structure and global error handling are usable, but `Base.metadata.create_all` replaces real migrations, `/api/ws` is mounted twice, and `CORS_ORIGINS=["*"]` is too permissive for production. |
| DB engine & session | [connection.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/database/connection.py) & [base.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/database/base.py) | **REUSE** | Solid SQLAlchemy 2.0 session lifecycle and PostgreSQL pool parameters (`pool_size=20`, `max_overflow=10`, `pool_pre_ping=True`). |
| DB seed script | [seed.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/database/seed.py) | **REPAIR** | Clean fleet/hospital initial dataset for Bengaluru dev demos; should become an explicit CLI/idempotent seed script and seed an initial verified admin bootstrap account (env-driven) rather than auto-resetting apps. |
| Core domain ORM models | [accident.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/accident.py), [ambulance.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/ambulance.py), [hospital.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/hospital.py), [emergency.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/emergency.py), [assignment.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/assignment.py), [route.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/route.py), [notification.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/notification.py) | **REPAIR** | Strong core 1:1 / 1:N relational modeling with clean status enums and cascade rules. Need indexes, missing columns (`Emergency.notes` / history, citizen reporter FK, user-to-hospital/ambulance ownership links, email channel tracking), and proper migrations. |
| User ORM model | [user.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/user.py) | **REBUILD** | Only has `id`, `name`, `email`, `password_hash`, `role`, `credential_id`, `created_at`. Missing `is_active`, `email_verified`, `email_verified_at`, `phone`, `hospital_id`, `ambulance_id`, `updated_at`, and token/verification tables. |
| Core schemas | [schemas/*.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/schemas) | **REUSE** / **REPAIR** | Strict Pydantic v2 field validation (`SensorDataInput`, `VALID_AMBULANCE_STATUSES`, `VALID_EMERGENCY_STATUSES`) can be reused directly; need auth, user, citizen-report, analytics, and pagination schemas added. |
| Accident service & tests | [accident_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/accident_service.py) | **REUSE** (minor **REPAIR**) | Properly persists raw sensor JSON alongside ML output (`accident_prediction`, `accident_probability`, `model_threshold`), prevents confirming `NORMAL`/`REJECTED` candidates, and prevents duplicate `Emergency` rows. Needs actor/source metadata (`SENSOR` vs `CITIZEN_REPORT`). |
| Emergency service | [emergency_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/emergency_service.py) | **REPAIR** | Strict finite-state transition map (`PERMITTED_EMERGENCY_TRANSITIONS`) and ambulance release on `COMPLETED`/`CANCELLED`. Currently discards `notes` except to logs and does not synchronize `TrafficService` corridor clearing on completion/cancellation. |
| Dispatch service | [dispatch_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/dispatch_service.py) | **REPAIR** | Clean atomic conditional `UPDATE` preventing double-assignment (`status == "AVAILABLE"` -> `"ASSIGNED"` and `assigned_ambulance_id IS NULL`) plus pre-dispatch route comparison. Needs PostgreSQL `SELECT FOR UPDATE SKIP LOCKED` and filtering `Hospital.is_active == True`. |
| Spatial service | [spatial_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/spatial_service.py) | **REPAIR** | PostGIS `ST_Distance` geography query + Haversine fallback is solid, though PostGIS isn't using indexed `Geography` columns yet and `find_nearest_hospitals` forgets `WHERE is_active = TRUE`. |
| Notification service | [notification_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/notification_service.py) | **REBUILD** | Mixed Twilio/FCM HTTP calls inline inside DB transactions, wrong `notification_type` check blocking Twilio from ever firing on dispatch (`DISPATCH_NOTICE` vs `DISPATCH_ALERT`), wrong recipient type (`Ambulance ...` string instead of phone), and bug accessing `notification.sent_at` instead of `notification.timestamp`. |
| Routing adapter | [routing_adapter.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/routing_adapter.py) | **REPAIR** | Clean upsert/retrieve interface for `RouteInfo`, though auto-generates dev mock routes silently on `GET` misses (`get_route_for_emergency`). |
| Traffic & signal service | [traffic_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/traffic_service.py) | **REPAIR** / **REBUILD** (persistence) | Custom Dijkstra across 3 strategies (`SHORTEST`, `FASTEST`, `CONGESTION_AWARE`) over 16 Bengaluru intersections & road segments computes genuinely distinct paths and predictive signal standbys. **Fatal flaw:** `_intersections` and `_active_corridors` live strictly in class-level Python memory (reset on restart, desynced across workers, missing `get_active_corridors()`). |
| WebSocket manager | [websocket_manager.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/websocket_manager.py) & [ws.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/ws.py) | **REPAIR** | Clean connect/ping/broadcast pattern, but single-process in-memory list (`active_connections`), unauthenticated `ws` endpoint broadcasting all system incidents/logs publicly, and `broadcast_sync` fails or blocks across workers (no Redis Pub/Sub). |
| Auth & OTP stack | [auth.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/auth.py) & [otp_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/otp_service.py) | **REBUILD** | Critical security flaws (detailed in Section 5). |
| Domain API routes | [accidents.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/accidents.py), [emergencies.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/emergencies.py), [ambulances.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/ambulances.py), [hospitals.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/hospitals.py), [notifications.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/notifications.py), [routing.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/routing.py), [traffic.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/traffic.py) | **REPAIR** | Business delegation works well, except RBAC/authentication is broken/absent, `/traffic/corridors` crashes `500`, `/accidents/reset` is public & destructive, and `auto_dispatch` WS broadcast has a broken import. |
| Utilities & tests | [distance.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/utils/distance.py), [datetime_utils.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/utils/datetime_utils.py), [conftest.py](file:///C:/Users/ISITA/desktop/SERN/backend/tests/conftest.py) | **REUSE** (tests need **REPAIR**) | Haversine and timezone-naive UTC helpers work reliably. Note [test_auth_and_reset.py](file:///C:/Users/ISITA/desktop/SERN/backend/tests/test_auth_and_reset.py#L6) bypasses `conftest.client` and hits the configured DB directly! |

### Backend Runtime Dependencies ([backend/requirements.txt](file:///C:/Users/ISITA/desktop/SERN/backend/requirements.txt))

- **Reuse:** `fastapi`, `uvicorn[standard]`, `sqlalchemy>=2.0.0`, `pydantic>=2.6.0`, `pydantic-settings>=2.2.0`, `python-multipart`, `httpx`, `pytest`, `pytest-asyncio`, `joblib`, `pandas`, `numpy`, `scikit-learn==1.6.1`, `dill`, `psycopg2-binary`, `geoalchemy2`.
- **Add for SERN 2.0:** `alembic` (migrations), `pwdlib[argon2]` or `passlib[bcrypt]` (password hashing), `pyjwt` (standard JWT with `exp`/`jti`/type validation), `pydantic[email]` (`EmailStr` validation), `redis` (Pub/Sub, rate limiting, token/OTP store), `slowapi` (rate limiting). *(Note: README/docstrings claim OSMnx and Redis are used, yet neither `osmnx` nor `redis` exists in `requirements.txt` or imports.)*

---

## 4. Broken or Incomplete Functionality

Verified directly through code inspection and isolated runtime probes (`audit_probe.py`):

1. **`GET /api/traffic/corridors` Crashes (`500 Internal Server Error`)**
   - [traffic.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/traffic.py#L42-L45) calls `TrafficService.get_active_corridors()`.
   - [traffic_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/traffic_service.py#L637-L1268) defines **no `get_active_corridors` method** (only private `_active_corridors: Dict[int, Dict[str, Any]]`). Verified with `TestClient`: returned HTTP `500` (`AttributeError: type object 'TrafficService' has no attribute 'get_active_corridors'`).
   - `test_traffic.py` never called `/api/traffic/corridors`, masking the bug.

2. **Auto-Dispatch Silently Drops `AMBULANCE_DISPATCHED` WebSocket Event**
   - In [accidents.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/accidents.py#L135), when `confirmed=True` and `auto_dispatch=True`, the route executes `from app.schemas.assignment import AssignmentResponse`.
   - `backend/app/schemas/assignment.py` **does not exist** (`AssignmentResponse` lives in [schemas/emergency.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/schemas/emergency.py#L36-L43)). The `ModuleNotFoundError` is swallowed at lines 160–161, silently suppressing the WebSocket broadcast.

3. **Destructive Global Database Wipe on Login/Register**
   - [App.jsx](file:///C:/Users/ISITA/desktop/SERN/frontend/src/App.jsx#L571-L618) calls `POST /api/accidents/reset` upon user registration and login.
   - [accidents.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/accidents.py#L176-L210) exposes `/api/accidents/reset` with **zero authentication**, deleting all `RouteInfo`, `Notification`, `Assignment`, `Emergency`, and `Accident` rows globally for every user in the system.

4. **Notification Bugs (`NotificationService` & External Integrations)**
   - In [notification_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/notification_service.py#L106-L108), Twilio only runs for `notification_type in ("SMS", "DISPATCH_ALERT")`, whereas [dispatch_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/dispatch_service.py#L273-L279) passes `notification_type="DISPATCH_NOTICE"` and `recipient=f"Ambulance {nearest_amb.registration_number}"` (not a phone number).
   - Line 146 checks `notification.sent_at` for WebSocket payload timestamp, whereas [models/notification.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/models/notification.py#L24) defines `timestamp`, causing `created_at` to always broadcast as `None`.
   - Synchronous `urllib.request.urlopen` calls to Twilio/FCM execute inside DB commit paths with no background worker or retry queue.

5. **Citizen Reporting Siloed in `localStorage` & Synthetic ML Sensor Hack**
   - [CitizenReportModal.jsx](file:///C:/Users/ISITA/desktop/SERN/frontend/src/components/CitizenReportModal.jsx#L36-L75) fabricates fake `gsensor`/`gyro`/`gps_speed` readings to satisfy `POST /api/accidents`, sends an ignored top-level `vehicle_size`, and stores the citizen's `description`, `severity`, and `status` only in `localStorage` (`sern_citizen_reports_<email>`). Dispatch operators cannot see citizen eyewitness descriptions from the backend.

6. **Incomplete Hospital, Ambulance, & Traffic Coordination**
   - **No user-to-resource scoping:** All 4 portals (`Administrator`, `Hospital Staff`, `Ambulance Staff`, `Public Citizen`) fetch the exact same unscoped `/api/accidents`, `/api/emergencies`, `/api/ambulances`, `/api/hospitals`, and `/api/notifications` lists. Hospital staff cannot distinguish their facility except on the client; ambulance crews aren't linked in DB to a specific `Ambulance` unit; citizens see all internal notifications and ambulance locations.
   - **Active hospital filters ignored in routing/dispatch:** [dispatch_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/dispatch_service.py#L82-L91) and [spatial_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/spatial_service.py#L116) query `db.query(Hospital).all()` without filtering `Hospital.is_active == True`, potentially routing to deactivated hospitals (while `assign_hospital` in `emergency_service.py` enforces `is_active == True`).
   - **Notes & Audit Trail Loss:** `EmergencyStatusUpdate.notes` is accepted by `PATCH /api/emergencies/{id}/status`, logged to stdout, and never persisted to any database column (`ReportsPage.jsx` exports `em.notes`, which is always empty, plus fabricates `4.2` min saved per corridor and hardcodes `"YES"` for Green Corridor).
   - **Traffic Graph Limited to Hardcoded Bengaluru Coordinates & RAM:** All 16 intersections and road segments are static constants in [traffic_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/traffic_service.py), and `TrafficService._intersections`/`_active_corridors` are ephemeral process-local dicts. Completing/cancelling an emergency does not clear its active green corridor.
   - **Redis Broker Unwired:** [docker-compose.yml](file:///C:/Users/ISITA/desktop/SERN/docker-compose.yml#L22-L31) starts `sern-redis`, and `README.md` lists Redis Event Broker, but neither `backend/requirements.txt` nor any Python module uses Redis.

---

## 5. Authentication and Email Diagnosis

### Why Current Auth & Email Are Unreliable

1. **Silent Role-Check Bypass (`require_roles` Never Returns `401`):**
   - [auth.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/auth.py#L78-L99) returns `None` when `Authorization` is omitted, malformed, expired, or has an invalid signature! Only valid JWTs with disallowed roles raise `403`.
   - Verified in probe: `POST /api/accidents/1/validate`, `POST /api/emergencies/1/dispatch`, and even `POST /api/traffic/preempt` with `Authorization: Bearer invalid.jwt.token` all returned **`200 OK`**.
   - Routes like `/api/accidents/reset`, `/api/emergencies/{id}/status`, `/api/emergencies/{id}/complete`, `/api/emergencies/{id}/cancel`, `/api/emergencies/{id}/assign-hospital`, `/api/hospitals` (POST/PATCH), `/api/ambulances/{id}/telemetry`, `/api/notifications`, `/api/routing`, and `/api/ws` have **no `Depends(...)` auth dependency at all**.

2. **Privilege Escalation on Registration (`Administrator` Without Passcode):**
   - [auth.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/auth.py#L164-L170) writes:
     ```python
     if payload.credential_id and payload.credential_id.strip() != "ADMIN-HQ-2026":
         raise HTTPException(status_code=403, ...)
     ```
     If `credential_id` is `""` or `None`, the `if` fails cleanly and registers an `Administrator` account with no passcode check. **Verified in probe:** returned `201 Created` (`role: "Administrator"`). Also, `ADMIN-HQ-2026` is hardcoded in both backend and frontend source, and `role` accepts arbitrary strings without allowlist validation.

3. **Insecure Password Hashing & Hardcoded JWT Secret:**
   - `AUTH_SECRET = "sern-jwt-dispatch-secret-2026-key"` is committed in [auth.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/auth.py#L17).
   - `hash_password` uses a single round of SHA-256 with a static application-wide prefix (`sern-salt-2026-`), vulnerable to GPU cracking and rainbow-table/precomputation attacks (no per-user salt, no Argon2/bcrypt work factor).
   - Tokens have 24-hour expiration, no refresh token rotation, and no server-side revocation (`jti` blocklist / session table).

4. **Frontend Silent Client-Side Fallback Masking Backend Failures:**
   - [auth.js](file:///C:/Users/ISITA/desktop/SERN/frontend/src/services/auth.js#L120-L233) wraps `sernApi.register` and `sernApi.login` in `try/catch` that falls back to `localStorage` plaintext passwords (`sern_registered_users`) and fake token `"sern-local-verified-token"` whenever backend requests fail (network error, cold-start timeout, `500`, or wiped Render ephemeral SQLite!). That caused "split-brain" accounts where a user appeared logged in locally without existing on the server.
   - Furthermore, [App.jsx](file:///C:/Users/ISITA/desktop/SERN/frontend/src/App.jsx#L247-L250) invokes `fetchData()` and `connectWebSocket()` immediately on mount even when `showLanding` or `showLogin` is active (before authentication).

5. **Broken / Unusable Email, OTP, and Password Reset Workflows:**
   - **OTP Endpoint Insecure & Unwired to Real Auth:** [auth.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/routes/auth.py#L259-L296) + [otp_service.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/services/otp_service.py#L16-L133):
     - Returns the raw 6-digit `"otp"` directly inside the `POST /api/auth/send-otp` HTTP response (`200 OK`, confirmed in probe: `'otp': '304454'`).
     - Stores OTPs in process-local `_OTP_CACHE`, overwriting shared phone/email cache keys, without rate limits or attempt lockouts.
     - `POST /api/auth/verify-otp` accepts an arbitrary client-supplied `role` (defaulting to `"Administrator"`) and mints a signed Admin JWT without looking up or creating a database `User` record (**verified in probe**).
   - **Zero Password Reset Flow:** [ForgotPasswordPage.jsx](file:///C:/Users/ISITA/desktop/SERN/frontend/src/ForgotPasswordPage.jsx#L8-L11) calls `alert("Password reset request submitted!")`. Neither frontend `api.js` nor backend `auth.py` implements `/forgot-password` or `/reset-password`.
   - **Zero Email Verification Flow:** Registration sets `isVerified: true` immediately without sending or verifying an email token.
   - **Unreliable Production SMTP (`render.yaml` & `smtplib`):** [render.yaml](file:///C:/Users/ISITA/desktop/SERN/render.yaml) configures **zero** `SMTP_*` environment variables, causing `OtpService` to silently fall back to `"SIMULATED_DISPATCH"`. Even with Gmail SMTP configured, synchronous `smtplib.SMTP(..., timeout=8)` on `port 587` inside request handlers blocks Uvicorn worker threads, fails intermittently on cloud free tiers (outbound SMTP throttling/timeouts), lacks structured bounce handling, and sends emails only for legacy `/auth/send-otp` — not verification, password reset, or emergency notifications.

---

## 6. Database Architecture and Recommendations

### Current Schema State
Eight SQLAlchemy tables created exclusively via `Base.metadata.create_all(bind=engine)` in [main.py](file:///C:/Users/ISITA/desktop/SERN/backend/app/main.py#L37):
- `users`, `accidents`, `ambulances`, `hospitals`, `emergencies`, `assignments`, `notifications`, `route_info`.

### Structural Gaps
1. **No Schema Migrations:** Changing `User` or `Emergency` columns over an existing database fails silently or crashes queries because Alembic is absent.
2. **Ephemeral SQLite in Cloud Deployment:** [render.yaml](file:///C:/Users/ISITA/desktop/SERN/render.yaml#L17-L18) forces `DB_ENGINE=sqlite`, meaning every Render deploy, sleep/wake recycle, or instance restart wipes all registered users, accidents, and emergencies while re-seeding only default ambulances/hospitals.
3. **In-Memory Traffic & Auth State:** `_intersections`, `_active_corridors`, and `_OTP_CACHE` live outside the DB, making multi-worker execution inconsistent and wiping state on restarts.
4. **Missing Domain Audit & Scoped Portal Links:** No table stores emergency audit history/notes, citizen-submitted eyewitness reports (`description`, `severity`, `reporter_user_id`), hospital bed/bay status, email verification/reset tokens, notification delivery provider logs, or user ownership (`user.hospital_id`, `user.ambulance_id`).

### SERN 2.0 Schema Recommendations (PostgreSQL 16 + PostGIS + Alembic)

- **REUSE + EXPAND** existing core tables:
  - `users`: add `phone`, `email_verified` (bool), `email_verified_at`, `is_active`, `approval_status` (`PENDING`, `APPROVED`, `REJECTED` for privileged staff), `hospital_id` (nullable FK), `ambulance_id` (nullable FK), `last_login_at`, `updated_at`.
  - `accidents`: add `source` (`ML_TELEMETRY`, `CITIZEN_REPORT`, `SIMULATOR`), `reporter_user_id` (nullable FK -> `users.id`), `reported_severity`, `description`, `address_label`.
  - `emergencies`: add `notes` / dedicated `emergency_events` timeline table (`id`, `emergency_id`, `actor_user_id`, `from_status`, `to_status`, `note`, `created_at`) so lifecycle timestamps and SLA durations (`time_to_validate`, `time_to_dispatch`, `time_to_scene`, `time_to_hospital`) can drive **real** Analytics & Reports instead of fabricated constants (`4.2`).
  - `hospitals`: add `email`, `emergency_capacity` / `available_beds` (optional coordination tracking), PostGIS `geom` column (`Geography(POINT, 4326)`) + GIST index.
  - `ambulances`: add `driver_name`, `crew_contact`, `home_station`, `geom` column (`Geography(POINT, 4326)`) + GIST index.
  - `notifications`: rename/unify `timestamp` -> `created_at`, add `channel` (`EMAIL`, `SMS`, `PUSH`, `WEBSOCKET`, `IN_APP`), `provider_message_id`, `error_detail`, `recipient_user_id` (nullable FK).
- **ADD** new tables:
  - `auth_tokens` / `verification_tokens`: `id`, `user_id`, `token_hash` (SHA-256 of opaque token or OTP hash), `purpose` (`EMAIL_VERIFY`, `PASSWORD_RESET`, `LOGIN_2FA`), `expires_at`, `used_at`, `attempt_count`.
  - `refresh_sessions`: `id`, `user_id`, `token_hash`, `expires_at`, `revoked_at`, `user_agent`, `ip_address`.
  - `traffic_intersections` & `green_corridors`: persist signal states, congestion index, preempted `emergency_id`, and corridor sequence in Postgres (with Redis cache/PubSub for 1s UI updates) instead of Python class dicts.
  - `audit_logs`: immutable actor, role, action, entity_type, entity_id, metadata JSON, IP, `created_at` (covering admin actions, resets, validations, preemptions).

---

## 7. Required API Contracts for the New Frontend

Keep domain field conventions compatible with existing ML/frontend schemas while enforcing strict JWT Bearer auth + role scoping:

### 1. Auth & Account Lifecycle (`/api/v1/auth`)
- `POST /auth/register`: `{ name, email, password, role, phone?, credential_id?, hospital_id?, ambulance_id? }` -> creates unverified/pending user (strict `role` enum: `Administrator | Hospital Staff | Ambulance Staff | Public Citizen`; Admin bootstrap disabled via public self-signup or requires server-only secret `ADMIN_REGISTRATION_CODE`, **never empty string**), sends verification email, returns `{ user, requires_verification: true }` (no raw OTP/token leaked!).
- `POST /auth/verify-email`: `{ token }` (or `{ email, code }`) -> marks `email_verified=True`.
- `POST /auth/resend-verification`: `{ email }` -> rate-limited resend.
- `POST /auth/login`: `{ email, password }` -> checks Argon2 hash + `email_verified` + `is_active` -> returns `{ access_token, refresh_token, token_type: "bearer", expires_in, user }`.
- `POST /auth/refresh` & `POST /auth/logout` -> rotates/revokes refresh session.
- `GET /auth/me` & `PATCH /auth/me` -> profile read/update with email re-verification if email changes.
- `POST /auth/forgot-password` -> rate-limited, always returns generic `200` to prevent account enumeration, dispatches single-use time-limited reset link/code via email.
- `POST /auth/reset-password`: `{ token, new_password }` -> validates hashed token, updates Argon2 hash, revokes active refresh sessions.
- **Admin approval routes** (optional if Hospital/Ambulance Staff require verification): `GET /admin/users`, `PATCH /admin/users/{id}/approval`.

### 2. Incidents & ML Detection (`/api/v1/accidents`)
- `POST /accidents/telemetry` (Auth: `Administrator | Ambulance Staff | Telemetry Device key`): runs existing `AccidentCreate` (`latitude`, `longitude`, `sensor_data`) -> ML inference -> persists `Accident` (`source="ML_TELEMETRY"`), broadcasts `ACCIDENT_REGISTERED`.
- `POST /accidents/citizen-report` (Auth: `Public Citizen` or any authenticated user): `{ latitude, longitude, vehicle_size?, severity?, description, address_label? }` -> persists citizen report **without fabricating fake accelerometer spikes**, creates triage candidate (`validation_status="PENDING"`, `source="CITIZEN_REPORT"`, `reporter_user_id`), notifies dispatchers.
- `GET /accidents` / `GET /accidents/{id}`: filtered by caller role (Citizens receive only their own submitted reports + sanitized public advisory summaries; Operators/Staff receive operational view).
- `POST /accidents/{id}/validate` (Auth: `Administrator` [or authorized dispatcher]): `{ confirmed, validation_notes, auto_dispatch }` -> validates candidate, creates `Emergency`, returns `{ accident, emergency }`.
- `POST /admin/system/reset-demo` (Auth: **strictly `Administrator` + `X-Confirm-Reset`**, only enabled when `ALLOW_DEMO_RESET=true`; **NEVER called automatically on login/register!**).

### 3. Emergencies, Dispatch & Coordination (`/api/v1/emergencies`)
- `GET /emergencies` / `GET /emergencies/{id}`: role-scoped (`Ambulance Staff` sees assigned unit missions + dispatch queue; `Hospital Staff` sees emergencies routed to their `hospital_id`; `Administrator` sees all; `Public Citizen` sees status of their own reported incidents only).
- `GET /emergencies/{id}/route-preview` (Auth: `Administrator | Ambulance Staff`).
- `POST /emergencies/{id}/dispatch` (Auth: `Administrator`, optionally specifying `ambulance_id` / `hospital_id` override or nearest).
- `PATCH /emergencies/{id}/status` (Auth: `Administrator | Ambulance Staff` for `EN_ROUTE`/`AT_SCENE`/`TRANSPORTING`, `Administrator | Hospital Staff` for hospital arrival/completion). Persists note into `emergency_events`, synchronizes ambulance & green corridor release.
- `POST /emergencies/{id}/assign-hospital` (Auth: `Administrator | Ambulance Staff`).
- `GET /emergencies/{id}/timeline`: returns chronological `emergency_events` for real SLA/audit metrics.

### 4. Fleet, Hospitals & Traffic (`/api/v1/ambulances`, `/hospitals`, `/traffic`, `/routing`)
- `POST /ambulances`, `PATCH /ambulances/{id}` (Auth: `Administrator`).
- `PATCH /ambulances/{id}/availability` & `/location` & `POST /ambulances/{id}/telemetry` (Auth: `Administrator` or owning `Ambulance Staff`).
- `POST /hospitals`, `PATCH /hospitals/{id}` (Auth: `Administrator`, or owning `Hospital Staff` for capacity/contact). `GET /hospitals` (Authenticated all roles).
- `GET /traffic/intersections`, `GET /traffic/corridors` (fixed!), `POST /traffic/preempt`, `POST /traffic/congestion`, `POST /traffic/corridors/{id}/evaluate-signals`, `POST /traffic/recalculate/{id}`, `POST /traffic/reset` (Mutating endpoints strictly `Administrator | Ambulance Staff` as appropriate; `Citizen` read-only or blocked from preemption).

### 5. Analytics, Reports & Notifications (`/api/v1/analytics`, `/reports`, `/notifications`, `/ws`)
- `GET /analytics/summary` (Auth: **strictly `Administrator`**): server-computed metrics (ML precision/validation rates, SLA response/dispatch times derived from `emergency_events`, fleet utilization, hospital load, vehicle breakdown) replacing client-only hacks.
- `GET /reports/emergencies` & `GET /reports/emergencies/export.csv` (Auth: `Administrator | Hospital Staff` scoped).
- `GET /notifications` & `PATCH /notifications/{id}/read`: user/role-scoped alerts + email/SMS delivery statuses.
- `WS /api/v1/ws?token=<access_token>` (or first-frame auth handshake): authenticates user & joins role/facility/unit channels instead of broadcasting global system data to anonymous sockets.

---

## 8. Recommended SERN 2.0 Architecture

```mermaid
flowchart TD
    UI["SERN 2.0 React SPA (4 Role Portals)"] -->|HTTPS REST + JWT| API["FastAPI API Gateway & RBAC Dependencies"]
    UI -->|WSS + Token Auth| WS["WebSocket Hub"]

    API --> AuthMod["Auth & Session Service (Argon2 + JWT + Email Tokens)"]
    API --> MLMod["ML Inference Adapter (AccidentPredictor 1.6.1)"]
    API --> DispatchMod["Dispatch & Emergency Lifecycle Service"]
    API --> TrafficMod["Routing & Green Corridor Service"]
    API --> NotifyMod["Notification Dispatcher"]

    MLMod --> PKL["AccidentDetectionML Model (.pkl)"]
    DispatchMod --> PG["PostgreSQL 16 + PostGIS"]
    AuthMod --> PG
    TrafficMod --> PG
    AuthMod --> Redis["Redis (Rate Limits, Refresh/OTP Cache, PubSub)"]
    WS <--> Redis
    NotifyMod --> Redis
    NotifyMod --> EmailAPI["Transactional Email API (Resend / Brevo HTTP API + SMTP Fallback)"]
    NotifyMod --> SMS["Twilio / Fast2SMS + FCM"]
```

Key architectural principles for SERN 2.0:
1. **Fail-Closed Auth & Strict RBAC:** Replace `require_roles`'s `return None` with mandatory `HTTPBearer` raising `401 Unauthorized` when missing/invalid, and `403 Forbidden` when role/resource ownership fails. **Zero** client-side password storage or local fallback auth in `localStorage`.
2. **Reliable Transactional Email Abstraction:** Interface `EmailProvider` using HTTPS transactional APIs (e.g., Resend or Brevo REST API via `httpx`) as primary in production so port-587 SMTP blocks never fail verification/password-reset emails, with SMTP retained only as configurable optional transport and explicit delivery status persistence in `notifications`/`audit_logs` (no silent `"SIMULATED_DISPATCH"` pretending emails succeeded!).
3. **Separate Codebase Structure:** Build SERN 2.0 in a clean namespace/directories (or dedicated `v2` structure upon approval) while keeping existing `frontend/` untouched as reference and reusing `AccidentDetectionML/` cleanly as a shared dependency.
4. **Database-Backed State + Redis Pub/Sub:** Move traffic signal state, corridors, notifications, and audit events into PostgreSQL/Redis so multi-worker deployments (`uvicorn --workers N`) behave deterministically.

---

## 9. Proposed Development Phases

| Phase | Objective | Deliverables |
|---|---|---|
| **Phase 2: Core Backend Foundation & Migrations** | Establish clean SERN 2.0 database & core setup without breaking `AccidentDetectionML` | Alembic setup targeting PostgreSQL + PostGIS (with SQLite dev compatibility), updated ORM models (`User`, `AuthToken`, `EmergencyEvent`, `CitizenReport`/`Accident` extensions, `TrafficIntersection`, `GreenCorridor`), fixed `AccidentPredictor`/`MLService` packaging, idempotent CLI seed script. |
| **Phase 3: Hardened Auth, RBAC & Reliable Email** | Solve the #1 root cause of current unreliability | Argon2 hashing, `PyJWT` access+refresh tokens, email verification & forgot/reset password endpoints, HTTPS email provider integration (Resend/Brevo + SMTP test transport), strict fail-closed `401`/`403` RBAC + entity-scoping (`hospital_id`, `ambulance_id`), rate limiting, comprehensive auth pytest suite. |
| **Phase 4: Operational Workflows & Realtime Hub** | Repair & harden core SERN workflows | Scoped accident/citizen-report ingestion, dispatch locking (`SELECT FOR UPDATE SKIP LOCKED`), real emergency timeline tracking, fixed `/traffic/corridors` + DB/Redis-backed signal state, authenticated WebSocket channels over Redis Pub/Sub, async notification queue. |
| **Phase 5: SERN 2.0 Frontend Portals** | Fresh UI tailored cleanly to all 4 portals | Clean React app/routes for: Public Citizen Portal, Ambulance Staff Cockpit, Hospital Trauma Unit Portal, Administrator Command Center + real SLA Analytics + real CSV/PDF Reports + Leaflet routing & live WS sync (zero `localStorage` auth fallbacks, zero login resets). |
| **Phase 6: End-to-End QA & Fresh Deployment** | Verify everything live before launch | Full API/ML/auth integration tests, frontend E2E tests against live local stack, staging deploy, email delivery verification, smoke audit. |

---

## 10. Proposed Fresh Deployment Architecture

### Why Current Deployment Fails ([render.yaml](file:///C:/Users/ISITA/desktop/SERN/render.yaml), [backend/Dockerfile](file:///C:/Users/ISITA/desktop/SERN/backend/Dockerfile), [frontend/vercel.json](file:///C:/Users/ISITA/desktop/SERN/frontend/vercel.json))
- Render Free Web Service sleeps after inactivity and uses **ephemeral local disk SQLite (`DB_ENGINE=sqlite`)**, wiping registered users and incidents regularly.
- `render.yaml` lacks `JWT_SECRET`, `SMTP_*` / transactional email API keys, and uses `CORS_ORIGINS="*"`.
- `backend/Dockerfile` omits `AccidentDetectionML/ml_module`, breaking ML predictor initialization inside container deployments.
- `frontend/package-lock.json` is out of sync with `package.json`, breaking `npm ci` in `frontend/Dockerfile`.

### Recommended Fresh SERN 2.0 Stack (Separate from Existing SERN Services)
1. **Frontend (Vercel — New Project):** React + Vite SPA built with synced lockfile, environment variables `VITE_API_BASE_URL=https://<sern2-api-domain>/api/v1` and `VITE_WS_URL=wss://<sern2-api-domain>/api/v1/ws`, SPA rewrite via `vercel.json`.
2. **Backend API + ML Worker (Render Web Service / Railway — New Service):** Fixed Docker image copying both `AccidentDetectionML/models` and `AccidentDetectionML/ml_module` (plus `dill>=0.3.8` + `scikit-learn==1.6.1`), running `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`. CORS strictly restricted to the new Vercel origin (`CORS_ORIGINS=["https://<sern2-frontend>.vercel.app"]`).
3. **Database (Managed PostgreSQL 16 + PostGIS):** Dedicated new database instance (e.g., Neon, Supabase Postgres with PostGIS enabled, or Render Managed PostgreSQL) completely isolated from the old SERN database.
4. **Redis Cache & Pub/Sub (Upstash Redis / Render Key Value):** Serverless TLS Redis (`REDIS_URL`) backing WebSocket Pub/Sub fan-out, rate limiting, and short-lived OTP/token state.
5. **Email Delivery (Resend or Brevo HTTPS API):** Verified sender domain/address using HTTPS REST API (`EMAIL_PROVIDER=resend` / `EMAIL_API_KEY`) so emails deliver reliably in `<1s` without Render port-587 SMTP failures, plus optional SMTP fallback for local development.
6. **Optional SMS / Push:** Twilio / Fast2SMS & FCM v1 triggered asynchronously only for verified phone/token targets.

---

## Open Decisions Needed Before Starting Implementation

1. **Email Provider Preference:** Should we build the primary SERN 2.0 email workflow around **Resend** or **Brevo** (free tiers, reliable HTTPS API on Render/Vercel), **Gmail SMTP** (via App Password), or **Mailpit/MailHog locally + Resend/Brevo in production**?
2. **Project Layout:** Should SERN 2.0 be developed inside a fresh branch / new top-level `v2/` (or clean replacement branches once promoted) while preserving all existing code on `main` / `feat/analytics-charts`, or initialized in a clean sibling structure?
3. **Hospital & Ambulance Staff Onboarding:** Can Hospital/Ambulance Staff register freely by selecting a facility/ambulance unit, or must an **Administrator** verify/approve staff accounts (or issue invite/facility codes) before granting operational access?
4. **Traffic Network Scope:** Should SERN 2.0 retain the curated Bengaluru road network graph (persisted in Postgres + dynamic Dijkstra), or do you also want live map routing integration (e.g., OSRM / OpenRouteService fallback for arbitrary coordinates)?
