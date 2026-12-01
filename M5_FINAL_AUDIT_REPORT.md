# M5 — SERN 2.0 Final Integration, Security & Deployment Readiness Audit Report

**Project:** SERN2 (`C:\Users\ISITA\OneDrive\Desktop\SERN2`)  
**Audit Date:** 2026-11-27  
**Audit Scope:** Phases 1–4 full-stack read-only code, architecture, security, routing, non-mutating simulator, database/migration, and automated verification audit (original `SERN` repository untouched; zero source/database modifications made during audit).

---

## 1. Executive Summary

| Audit Domain | Overall Status | Summary Assessment |
|---|---|---|
| **End-to-End Integration (Backend APIs & Data Flow)** | **PASS WITH LIMITATIONS** | Core M1–M4 `/api/v1/*` lifecycle works cleanly end to end; legacy Phase 1 `/api/*` endpoints remain mounted with weaker ownership/routing guards. |
| **Role-Based Access Control & Security** | **PASS WITH LIMITATIONS** | `/api/v1/*` routes enforce strict RBAC and resource scoping; static SHA-256 password hashing, legacy `/api/*` bypasses, global unfiltered WebSocket broadcasts, and lack of rate limiting block production readiness. |
| **OSM Road-Network Routing & Recommender** | **PASS WITH LIMITATIONS** | Custom Dijkstra over `bengaluru_osm_graph.json` is 100% connected across 20 nodes / 36 edges with zero straight-line fallback on failures; graph granularity is arterial-only and `refresh_from_overpass` does not rebuild graph geometry on disk. |
| **Dispatch Simulator Non-Mutation (`POST /api/v1/dispatch/simulate`)** | **PASS** | Bit-for-bit SHA-256 verification across all 14 SQLite tables and 5-thread concurrency test prove zero database writes, notifications, audits, or held locks. |
| **Hospital Acceptance & Handover Workflow** | **PASS** | Strictly gated (`PENDING_ACCEPTANCE -> ACCEPTED` + ambulance `AT_HOSPITAL`); rejection preserves active mission for re-routing; unit released only when no active assignment remains. |
| **Frontend Portals (`Admin`, `Ambulance`, `Hospital`, `Citizen`)** | **PASS WITH LIMITATIONS** | ESLint (`--max-warnings=0`) and Vite production build (`2,340` modules) pass; portals wire to real `/api/v1/*` APIs without hardcoded incidents, though real-browser interactive M4 UI verification has not yet been performed and minor UX/bundle gaps exist. |
| **Database Integrity & Migrations** | **PASS WITH LIMITATIONS** | SQLite `PRAGMA integrity_check` returns `ok`, `PRAGMA foreign_key_check` has 0 violations, full Alembic `upgrade -> downgrade base -> upgrade` passes cleanly; one pre-M4 legacy row (`emergencies.id=1`) carries `hospital_acceptance_status='NOT_ASSIGNED'`. |
| **Production Deployment Readiness** | **FAIL** | Blocked until password hashing upgrade, legacy route hardening/deprecation, scoped WebSockets, Dockerfile `ml_module` fix, strict production config (`DEBUG=False`, `JWT_REQUIRE_CONFIGURED=True`, explicit CORS), PostgreSQL deployment, and rate limiting are addressed. |

### Verdict Answers
- **Is SERN functionally integrated?** **Yes (backend APIs and React role portals are integrated cleanly across citizen reporting, admin verification, ML advisory, OSM Dijkstra routing, non-mutating simulation, dispatch approval, hospital acceptance/handover, analytics, and exports), with residual legacy `/api/*` paths still active.**
- **Is the product safe enough for a controlled demonstration?** **Yes**, provided `DEMO_STAFF_LOGIN_ENABLED` is used intentionally in an isolated local environment with strict network access, after resolving or noting the legacy `emergencies.id=1` record and avoiding legacy `/api/emergencies/*/complete` / `/api/accidents/reset` calls.
- **Is it ready for production deployment?** **No.** Critical/High security hardening and deployment blockers must be resolved first.
- **What must be fixed before deployment?** See Section 12 (*Production Deployment Blockers*) and Section 14 (*Prioritized Remediation Plan*).
- **What still requires manual real-browser or real-world validation?** Full interactive Chrome walkthrough of the new M4 portals (`CitizenPortal`, `AmbulancePortal`, `HospitalPortal`, `AdminPortal`), Leaflet map rendering & click-to-pick online/offline behavior, Recharts responsiveness across mobile/desktop, multipart image upload & CSV/PDF browser downloads, live WebSocket multi-tab event delivery, and real-world PostgreSQL/PostGIS + live SMS/email gateway credentials.

---

## 2. Architecture Overview

### Frontend (`frontend/src/`)
- **Entry & Routing**: [App.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/App.jsx) manages `pushState` routes (`/`, `/login`, `/staff-login`, `/register`, `/session`), theme context ([ThemeContext.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/context/ThemeContext.jsx)), and JWT session hydration ([AuthContext.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/context/AuthContext.jsx)).
- **Public Landing & Auth**: [LandingPage.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/LandingPage.jsx) (`HeroSection`, `AboutSection`, `FeaturesSection`, `Footer`) and [LoginPage.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/auth/LoginPage.jsx) (`CitizenLogin`, `CitizenRegistration`, `StaffLogin`, `StaffRoleSelector`).
- **Authenticated Role Workspace (`frontend/src/components/portal/`)**:
  - [RoleWorkspace.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/RoleWorkspace.jsx) routes authenticated sessions by `user.role` and connects live WebSocket events via [useOperationsSocket.js](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/hooks/useOperationsSocket.js).
  - [CitizenPortal.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/CitizenPortal.jsx): Incident submission (Leaflet pick / device GPS / manual entry + multipart image upload), report status + `MORE_INFO_REQUESTED` follow-up, [EvidenceThumb.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/EvidenceThumb.jsx), scoped notifications.
  - [AmbulancePortal.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AmbulancePortal.jsx): Active mission progression (`EN_ROUTE -> AT_SCENE -> TRANSPORTING -> AT_HOSPITAL`), OSM two-leg route map, unit readiness toggle (`AVAILABLE` / `ON_HOLD`), timestamped GPS updates, alerts.
  - [HospitalPortal.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/HospitalPortal.jsx): Incoming patient accept/reject (`PENDING_ACCEPTANCE -> ACCEPTED` / `REJECTED`), explicit `AT_HOSPITAL` handover confirmation, bed/ICU/trauma reporting, snapshot audit table, alerts.
  - [AdminPortal.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AdminPortal.jsx): Overview OSM map ([OsmOperationsMap.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/OsmOperationsMap.jsx)), [AdminIncidentsPanel.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminIncidentsPanel.jsx), [AdminDispatchPanel.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminDispatchPanel.jsx), [AdminFleetHospitalPanel.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminFleetHospitalPanel.jsx), [AdminAnalyticsAuditPanel.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminAnalyticsAuditPanel.jsx) (`recharts` charts + CSV/PDF downloads).
  - **API Client**: [apiClient.js](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/apiClient.js) (`apiRequest`, `apiDownloadBlob`) + [operationsService.js](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/operationsService.js).

### Backend (`backend/app/`) & ML (`AccidentDetectionML/`)
- **FastAPI Entry**: [main.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py) mounts 10 Phase 1 `/api/*` routers (`health`, `accidents`, `ambulances`, `emergencies`, `hospitals`, `notifications`, `routing`, `traffic`, `auth`, `ws`) and 12 Phase 2 `/api/v1/*` routers (`audits`, `incidents`, `ml_advisory`, `fleet_v1`, `hospitals_v1`, `assignments_v1`, `routing_v1`, `dispatch_v1`, `handover_v1`, `analytics_v1`, `reports_v1`, `notifications_v1`) totaling **78 OpenAPI HTTP paths** plus WebSocket `/api/ws`.
- **Database Models (`backend/app/models/`)**: 13 domain tables (`users`, `accidents`, `ambulances`, `hospitals`, `emergencies`, `assignments`, `route_info`, `notifications`, `incidents`, `incident_media`, `incident_events`, `hospital_capacity_history`, `audit_logs`) plus `alembic_version`. Managed by reversible migrations `0001`–`0005`.
- **ML Integration**: [ml_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ml_service.py) wraps `AccidentDetectionML/ml_module/predictor.py` (`AccidentPredictor` loading Random Forest `accident_detection_final.pkl`, binary crash prediction + threshold `0.3357`). Results feed only advisory fields / `PENDING_VERIFICATION` queues and cannot auto-verify or dispatch when using the M2–M4 pipeline.
- **Routing, Recommender, Analytics & Exports**: [osm_routing_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/osm_routing_service.py) + [bengaluru_osm_graph.json](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/data/bengaluru_osm_graph.json), [recommendation_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/recommendation_service.py), [analytics_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/analytics_service.py), [report_export_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/report_export_service.py).

### Architectural / Hygiene Observations
1. **Dual API Surface (Legacy `/api/*` vs Hardened `/api/v1/*`)**: Legacy dispatch (`DispatchService` using Haversine/PostGIS), legacy traffic pre-dispatch (`TrafficService` using in-memory intersections), legacy route mock generator (`RoutingAdapterService.generate_dev_mock_route`), and unscoped emergency/notification/hospital endpoints coexist with `/api/v1/*`.
2. **Dead / Unreferenced Artifacts**: [AuthenticatedPreview.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/auth/AuthenticatedPreview.jsx) (unreferenced after `RoleWorkspace` replaced it in `App.jsx`) and [otp_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/otp_service.py) (unused after OTP endpoints returned `410`).
3. **Requirements Audit**: All 3rd-party modules imported across `backend/app/` (`fastapi`, `sqlalchemy`, `pydantic`, `pydantic_settings`, `httpx`, `PIL`/`pillow`, `fpdf`/`fpdf2`, `uvicorn`, `python-multipart`, `alembic`, `ml_module`) are represented in `backend/requirements.txt`, except `AccidentDetectionML` runtime package deps (`numpy`, `pandas`, `scikit-learn`, `joblib`, `ml_module`) are decoupled and `ml_module` is omitted from `backend/Dockerfile`.

---

## 3. End-to-End Journey Verification Matrix

| Journey & Step | Backend Endpoint / Service | Frontend UI Wire | Verification Level | Status |
|---|---|---|---|---|
| **Journey A: Citizen Incident Reporting** | | | | |
| A1. Citizen registers & logs in | `POST /api/auth/register`, `/api/auth/login` | `CitizenRegistration.jsx`, `CitizenLogin.jsx` | Pytest (`test_demo_staff_auth.py`), Phase 1 Chrome E2E | **PASS** |
| A2–A3. Report incident + GPS + image upload | `POST /api/v1/incidents`, `UploadService` | `CitizenPortal.jsx`, `OsmOperationsMap` (`pickMode`) | Pytest (`test_m2`), Frontend Build (`vite`); **M4 browser UI not run** | **PASS WITH LIMITATIONS** |
| A4. Citizen views own incident + status + media | `GET /api/v1/incidents`, `.../media/{id}` | `CitizenPortal.jsx`, `EvidenceThumb.jsx` | Pytest (`test_m2`), Static Inspection | **PASS WITH LIMITATIONS** |
| A5–A7. Admin requests info & citizen responds | `POST .../request-info`, `POST .../more-info` | `AdminIncidentsPanel.jsx`, `CitizenPortal.jsx` | Pytest (`test_m2`), Static Inspection | **PASS WITH LIMITATIONS** |
| A8–A9. Admin verify/reject w/ reason + citizen alert | `POST .../verify`, `POST .../reject`, `GET /api/v1/notifications` | `AdminIncidentsPanel.jsx`, `CitizenPortal.jsx` | Pytest (`test_m2`, `test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| **Journey B: Emergency Dispatch** | | | | |
| B1. Admin approves dispatch authorization | `POST /api/v1/incidents/{id}/approve-dispatch` | `AdminIncidentsPanel.jsx` | Pytest (`test_m2`, `test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| B2–B4. Simulate dispatch (non-mutating + exclusions) | `POST /api/v1/dispatch/simulate`, `RecommendationService` | `AdminDispatchPanel.jsx` | Pytest (`test_m4`) + M5 Temp-DB Hash Proof (`bit_for_bit_identical=True`) | **PASS** |
| B5. Explicit Admin dispatch approval + OSM route | `POST /api/v1/dispatch/approve`, `AssignmentService` | `AdminDispatchPanel.jsx` | Pytest (`test_m4`), Concurrency Test (`test_m3`) | **PASS WITH LIMITATIONS** |
| B6–B8. Crew receives mission, updates status, Hospital alerted | `GET /api/v1/emergencies/my-missions`, `PATCH /v1/ambulances/{id}/status` | `AmbulancePortal.jsx`, `HospitalPortal.jsx` | Pytest (`test_m3`, `test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| **Journey C: Hospital Acceptance & Handover** | | | | |
| C1. Hospital sees only own incoming emergencies | `GET /api/v1/emergencies/incoming` | `HospitalPortal.jsx` | Pytest (`test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| C2–C3. Explicit accept or reject (reason mandatory, preserves mission) | `POST .../hospital-accept`, `POST .../hospital-reject` | `HospitalPortal.jsx`, `AdminDispatchPanel.jsx` | Pytest (`test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| C4–C7. `AT_HOSPITAL` + Handover resolves case & frees unit | `PATCH .../ambulances/{id}/status`, `POST .../handover` | `AmbulancePortal.jsx`, `HospitalPortal.jsx` | Pytest (`test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| C8. Citizen receives updated completion notification | `NotificationService`, `GET /api/v1/notifications` | `CitizenPortal.jsx` | Pytest (`test_m4`), Static Inspection | **PASS WITH LIMITATIONS** |
| **Journey D: Role Isolation** | | | | |
| D1. Citizen isolated to own incidents/notifications | `IncidentService`, `notifications_v1.py` | `RoleWorkspace.jsx` | Pytest (`test_m2`, `test_m4`) — *caveat: WS broadcasts unfiltered* | **PASS WITH LIMITATIONS** |
| D2. Ambulance staff isolated to own unit/missions (`/api/v1`) | `FleetService`, `AssignmentService`, `HandoverService` | `AmbulancePortal.jsx` | Pytest (`test_m3`, `test_m4`) — *caveat: legacy `/api` routes weaker* | **PASS WITH LIMITATIONS** |
| D3. Hospital staff isolated to own hospital (`/api/v1`) | `HospitalService`, `HandoverService` | `HospitalPortal.jsx` | Pytest (`test_m3`, `test_m4`) — *caveat: legacy `/api` routes weaker* | **PASS WITH LIMITATIONS** |
| D4. Unauthorized direct API calls rejected (`401`/`403`) | `require_roles(...)`, resource guards | Route guard in `App.jsx` | Pytest (`test_m1`–`test_m4`) across all `/api/v1/*` routes | **PASS WITH LIMITATIONS** |

*Note: All M4 browser UI flows in Journeys A–D require manual interactive Chrome verification.*

---

## 4. Role-Based Access Verification Matrix

| Endpoint Group | Public / Unauth | Public Citizen | Ambulance Staff | Hospital Staff | Administrator | Notes & Evidence |
|---|---|---|---|---|---|---|
| `GET /`, `GET /api/health` | Allow (`200`) | Allow | Allow | Allow | Allow | Public health probe; returns DB & ML availability only. |
| `POST /api/auth/register` | Citizen Only | Citizen Only | `403` | `403` | `403` | Hard-enforced `Public Citizen` role (`auth.py` L468). |
| `POST /api/auth/login` / `staff-login` | Allow (creds req.) | `/login` only | `/staff-login` | `/staff-login` | `/staff-login` | Cross-endpoint role login strictly blocked (`403`/`401`); legacy OTP returns `410`. |
| `POST /api/v1/incidents` & `/{id}/more-info` | `401` | Own Only | `403` | `403` | `403` | Ownership verified by `reporter_user_id == sub`. |
| `GET /api/v1/incidents` & `/{id}` & `media/{mid}` | `401` | Own Only | Assigned Only | Routed Only | All | Verified in `test_m2_incidents_and_ml_advisory.py`. |
| `POST /api/v1/incidents/{id}/verify\|reject\|request-info\|approve-dispatch\|assign\|ml-advisory` | `401` | `403` | `403` | `403` | Allow | Verified `401`/`403` boundaries in `test_m1` & `test_m2`. |
| `GET/PATCH /api/v1/ambulances/*` | `401` | `403` | Own Unit Only (status/loc) | `403` | Full CRUD / Approval | Verified in `test_m3_fleet_hospitals_assignments.py`. |
| `GET/PATCH /api/v1/hospitals/*` | `401` | `403` | `403` | Own Hosp Only (capacity/hist) | Full CRUD / Approval | Verified in `test_m3_fleet_hospitals_assignments.py`. |
| `POST /api/v1/routing/route` & `GET /status` | `401` | `403` | Allow | Allow | Allow | `POST /api/v1/routing/refresh-osm` restricted to Admin (`403` others). |
| `POST /api/v1/dispatch/simulate` & `approve` | `401` | `403` | `403` | `403` | Allow | Verified in `test_m4_routing_dispatch_handover_analytics.py`. |
| `GET /api/v1/emergencies/incoming`, `hospital-accept\|reject`, `handover` | `401` | `403` | `403` | Own Hosp Only | Allow | Hospital B gets `403` on Hospital A cases (`test_m4`). |
| `GET /api/v1/emergencies/my-missions` | `401` | `403` | Own Unit Only | `403` | Allow | Verified in `test_m4`. |
| `GET /api/v1/notifications` | `401` | Own Only | Own Unit Only | Own Hosp Only | All | Verified in `test_m4`. |
| `GET /api/v1/analytics/summary`, `/audits*`, `/reports/export` | `401` | `403` | `403` | `403` | Allow | Admin-only verified in `test_m1` & `test_m4`. |
| **WebSocket `/api/ws`** | Reject `1008` | **GLOBAL FEED (Issue)** | **GLOBAL FEED** | **GLOBAL FEED** | **GLOBAL FEED** | Authenticates token + inactive check, **lacks channel/role filtering**. |
| **Legacy `/api/emergencies/*`, `/api/notifications`, `/api/ambulances/*`, `/api/hospitals`** | `401` | `403` (except missing ownership inside staff roles) | **Weak/Missing Scoping (Issue)** | **Weak/Missing Scoping (Issue)** | Allow | See Security Findings S-02 & S-03 below. |

---

## 5. Security Findings with Severity & Evidence

| ID | Severity | Finding | Code / Location Evidence | Realistic Impact |
|---|---|---|---|---|
| **S-01** | **HIGH** | **Weak password hashing (static salt + single-pass SHA-256)** | [auth.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py) `hash_password` (L284–286): `sha256("sern-salt-2026-" + password)` | Fast offline GPU cracking and duplicate-password visibility across leaked DB rows. |
| **S-02** | **HIGH** | **Legacy `/api/*` endpoints bypass unit/hospital scoping & M4 handover gate** | [emergencies.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/emergencies.py) L23–85, L157–226 (`GET`, `PATCH status`, `POST complete`, `POST assign-hospital`); [notifications.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/notifications.py) L16–65; [hospitals.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals.py) L79–105 | Any `Ambulance Staff` or `Hospital Staff` can read all citizens' emergency notifications, alter or complete *any* emergency bypassing `AT_HOSPITAL` + hospital handover, or view all hospital records. |
| **S-03** | **HIGH** | **Fail-open legacy ownership helpers when `ambulance_id`/`hospital_id` & `credential_id` are unset** | [ambulances.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ambulances.py) `_assert_ambulance_access` (L31–36) & [hospitals.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals.py) `_assert_hospital_access` (L25–30) (`if bound_id is not None or cred_id:`) | Unbound staff DB accounts (such as existing Phase 1 `users` rows 1–3) silently pass ownership checks on legacy `/api/ambulances/*` and `/api/hospitals/*`. (`/api/v1/*` services fail closed properly.) |
| **S-04** | **HIGH** | **Unfiltered WebSocket broadcast leaks reporter PII & incident locations to all roles** | [websocket_manager.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/websocket_manager.py) L35–55; [incident_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/incident_service.py) L273, L558, L620, L743; [notification_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/notification_service.py) L137 | Any authenticated `Public Citizen` connected to `/api/ws` receives `INCIDENT_REPORTED` / `NOTIFICATION_RECORDED` frames containing other citizens' names, emails, GPS coords, and emergency alerts. Also passes bearer JWT in `/api/ws?token=...` query string. |
| **S-05** | **HIGH** | **No rate limiting / brute-force / upload/export throttling** | [main.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py), [auth.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py) | Enables credential stuffing against `/api/auth/login` & `/staff-login`, account spam on `/register`, disk saturation via repeated multipart uploads, and CPU exhaustion on PDF exports or Overpass pings. |
| **S-06** | **MEDIUM** | **Legacy Haversine auto-dispatch & hardcoded coordinate fallbacks bypass OSM & human verification** | [accident_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/accident_service.py) L177–183 (`auto_dispatch=True`); [emergencies.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/emergencies.py) L108; [routing.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/routing.py) L39–77; [traffic.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/traffic.py) L186–188 | Legacy routes allow mock route fabrication (`MEMBER_4_ROUTING_MOCK_DEV`), fallback `(12.9716, 77.5946)` routing on citizen incidents (`accident_id=None`), and allow `Ambulance Staff` to reset global traffic signals. |
| **S-07** | **MEDIUM** | **Development defaults active in config (`DEBUG=True`, `CORS_ORIGINS=["*"]`, `JWT_REQUIRE_CONFIGURED=False`)** | [config.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py) L12–20, L59–69; [main.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py) L87–88 | If deployed without production `.env` overrides, unhandled exceptions return raw error details, arbitrary web origins can call the API, and missing `JWT_SECRET` generates ephemeral secrets per worker. |
| **S-08** | **MEDIUM** | **`AuditLog` immutability enforced at ORM instance level only, not DB trigger/privilege level** | [audit_log.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/audit_log.py) L23–30 (`before_update` / `before_delete`) | No HTTP update/delete routes exist, so API users cannot alter audits, but bulk SQL/ORM `query(AuditLog).delete()` or direct DB access would bypass ORM instance listeners unless DB triggers/REVOKE are added. |
| **S-09** | **MEDIUM** | **JWT stored in `localStorage` & numeric `sub` accepted when DB user row is missing** | [AuthContext.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/context/AuthContext.jsx); [auth.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py) L365–376 | XSS would expose bearer tokens in `localStorage`; hard-deleting a user row does not invalidate an unexpired signed token (`if db_user is not None`). |
| **S-10** | **LOW** | **Orphaned disk media on `POST /api/accidents/reset` & CSRF notes** | [accidents.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/accidents.py) L226–234; `UploadService` | Bearer-header REST calls resist traditional cookie CSRF; `reset` clears `IncidentMedia` DB records without unlinking files in `uploads/`. |

**Positive Security Controls Verified**:
- **SQL Injection Safety**: All SQLAlchemy queries use bound ORM expressions or parameterized `:param` bindings ([spatial_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/spatial_service.py) L44–55, [0002_phase2_core_schema.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0002_phase2_core_schema.py) L218); zero raw string-interpolated queries.
- **File Upload & Download Defense**: [upload_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/upload_service.py) enforces strict 5 MB byte cap, extension/MIME/magic-header parity, Pillow `verify()` + 40M pixel decompression-bomb limit, UUID disk filenames, `resolve().is_relative_to(upload_root)`, and `X-Content-Type-Options: nosniff` on [incidents.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/incidents.py) L254.
- **CSV & PDF Exports**: Verified empirically in M5 audit script (`=`, `+`, `-`, `@`, `\t` prefixed with `'`); exports restrict to `Administrator` (`403` others), stamp metadata headers, and omit `actor_email` / reporter emails.

---

## 6. OSM Routing & Graph Reliability Assessment

### Empirical Verification (`bengaluru_osm_graph.json` + `OSMRoutingService`)
- **Metadata & Bounds**: `source: "OSM_CACHED_EXTRACT"`, `osm_region: "Bengaluru Metropolitan Arterial Road Network"`, `attribution: "© OpenStreetMap contributors"`, `extracted_at: "2026-11-27T00:00:00Z"`, bounding box `lat [12.84, 13.09]`, `lon [77.47, 77.79]`, `max_snap_distance_km: 8.0`.
- **Graph Connectivity**: **20 nodes, 36 edges** (`oneway_edge_count: 0`), **380 / 380 directed node pairs reachable** (`unreachable_pairs: []`, `all_pairs_connected: true`). Every edge `distance_km >= haversine_distance(u, v)` (ratios `1.000` to `1.345`), and custom detour tests confirm path selection traverses graph edges rather than straight-line Haversine.
- **Route Distinction & Failure Handling**:
  - Valid road routes return `route_available: True`, `eta_is_estimate: True`, `"Estimated travel time (live traffic unavailable)"`, GeoJSON `LineString` matching edge waypoints, and `leaflet_latlngs`.
  - Disconnected nodes (`DISCONNECTED_ROAD_NETWORK`), out-of-coverage coords (`OUTSIDE_COVERAGE_AREA`), out-of-snap-radius coords (`OUTSIDE_SNAP_RADIUS`), and invalid graphs (`InvalidGraphError` / `OSM_DATA_UNAVAILABLE`) fail explicitly with `distance_km: None` and zero straight-line substitution.
  - Stale ambulance GPS (`UNREPORTED` / `STALE > 30m`) and hospital capacity (`UNREPORTED` / `STALE > 120m`) are cleanly separated via [RecommendationService](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/recommendation_service.py), returning `null` live bed counts when stale.

### Identified Routing Limitations
1. **Access/Egress Connector Approximation** ([osm_routing_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/osm_routing_service.py) L447–459): Distance between exact origin/destination GPS coordinates and the snapped arterial intersection (allowed up to `8.0` km per end) uses Haversine distance at an assumed `30 km/h` speed.
2. **Coarse Arterial Graph Density & Lack of One-Way Street Constraints**: Suitable for regional simulation/demonstration (20 major Bengaluru junctions), not street-level turn-by-turn routing.
3. **`refresh_from_overpass` Does Not Update Graph Cache on Disk** (L151–173): Probes Overpass API connectivity safely without corrupting `_cached_graph`, but does not convert Overpass ways into graph nodes/edges; cache staleness (`is_cache_stale`) checks in-memory load time rather than JSON `extracted_at`, and cache state lacks a `threading.Lock`.

---

## 7. Dispatch Simulator Non-Mutation Evidence

Executed isolated verification on a temporary copy of `backend/sern.db` (`sim_audit.db` / `conc_sim.db`) containing all 14 tables:
- **Sequential & Multi-Strategy Non-Mutation Check**: Invoked `POST /api/v1/dispatch/simulate` (`DISTANCE`, `FASTEST`, `CONGESTION_AWARE`) against a `DISPATCH_APPROVED` incident (`1` eligible ambulance, `6` hospitals evaluated). All three calls returned HTTP `200`, and SHA-256 hashes + row counts of **all 14 tables** (`accidents`, `alembic_version`, `ambulances`, `assignments`, `audit_logs`, `emergencies`, `hospital_capacity_history`, `hospitals`, `incident_events`, `incident_media`, `incidents`, `notifications`, `route_info`, `users`) were **100% bit-for-bit identical** before and after (`bit_for_bit_identical: True`, `changed_tables: []`).
- **Concurrency & Lock Check**: Dispatched 5 concurrent threads calling `POST /api/v1/dispatch/simulate` simultaneously (all 5 returned `200`), followed immediately by a write via `POST /api/v1/dispatch/approve` (`201 Created`) — confirming simulation holds no lingering locks or uncommitted transactions.
- **Dispatch Approval Integrity**: Static + automated verification confirms [dispatch_v1.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/dispatch_v1.py) validates `DISPATCH_APPROVED`, verifies OSM routability *before* mutating any table, executes atomic conditional SQL `UPDATE` in [assignment_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/assignment_service.py), prevents concurrent double-booking (`test_concurrent_assignment_safety_prevents_double_booking`), and persists OSM `RouteInfo`.

---

## 8. Hospital Handover Correctness

Verified across [HandoverService](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/handover_service.py), [FleetService](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/fleet_service.py), and `test_hospital_accept_reject_and_explicit_handover_enforcement`:
- **Incoming Scoping**: `Hospital Staff` can read/act only on emergencies assigned to their hospital (`403` across hospitals).
- **Accept / Reject Rules**: Rejecting requires reason length `>= 3`, transitions `hospital_acceptance_status='REJECTED'`, clears `hospital_id` to `None`, notifies ambulance/citizen/admin, records `HOSPITAL_PATIENT_REJECTED` audit, and **does NOT complete/cancel the emergency or release the ambulance**.
- **Handover Enforcement**: `confirm_handover` requires BOTH `hospital_acceptance_status == 'ACCEPTED'` and assigned ambulance `status == 'AT_HOSPITAL'` (`409` otherwise). On confirmation, it transitions emergency -> `COMPLETED`, `hospital_acceptance_status` -> `HANDED_OVER`, incident -> `RESOLVED`, active assignment -> `COMPLETED`, emits `PATIENT_HANDOVER_CONFIRMED`, and restores unit status to `AVAILABLE` **only if no other `ACTIVE` assignment exists** (`other_active` check at L472–481).
- **Caveat**: Legacy Phase 1 `POST /api/emergencies/{id}/complete` can bypass this workflow unless restricted/retired (Finding S-02).

---

## 9. Frontend Integration Findings

| Area | Verified Behavior | Findings / Limitations |
|---|---|---|
| **Data Authenticity** | `CitizenPortal`, `AmbulancePortal`, `HospitalPortal`, and `AdminPortal` fetch all records from live `/api/v1/*` APIs via `operationsService.js`; citizen report coordinates start blank and analytics display clear empty states (`has_sufficient_data=false`) when DB has zero incidents. | Approved landing page [FeaturesSection.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/FeaturesSection.jsx) (L60–88) still states bed capacity and Phase 2 admin UI are "Planned". |
| **Forms, Errors & Loading** | All portals track busy/loading/banner states (`role="status"` / `role="alert"`) and parse FastAPI `422` validation details in `apiClient.js`. | [HospitalPortal.jsx](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/HospitalPortal.jsx) (L53–63): WebSocket-triggered reloads overwrite unsaved `capForm` inputs mid-edit. Multipart upload lacks a byte progress indicator. |
| **Maps & Charts** | `OsmOperationsMap.jsx` uses custom `L.divIcon` SVG/CSS markers (avoiding Vite Leaflet PNG asset bugs), renders GeoJSON/Dijkstra polylines, supports click-to-pick coords, and carries `© OpenStreetMap contributors`. `AdminAnalyticsAuditPanel.jsx` uses Recharts (`BarChart`, `PieChart`, `LineChart`) with date filters. | Online OSM tiles (`tile.openstreetmap.org`) and Google Fonts degrade cleanly offline, though without offline tile caching. Main Vite JS bundle is `1,050.41 kB` (`297.44 kB` gzip) without code splitting. |
| **Missing Portal UI Controls** | Core triage, dispatch simulation/approval, fleet/hospital registration & approval, audits, and CSV/PDF Blob downloads are wired cleanly. | No UI controls yet for binding `assigned_staff_user_id` (`POST /v1/ambulances/{id}/assign-staff`) or hospital deactivation (`PATCH /v1/hospitals/{id}`) in `AdminFleetHospitalPanel.jsx`. |
| **WebSockets & Accessibility** | `useOperationsSocket.js` connects to `/api/ws?token=...` with exponential backoff (`1500ms * 1.6^n`) and `vite.config.js` enables `ws: true`. Theme toggle (`light`/`dark`), skip link, and form `aria-*` attrs are present. | Incident table rows in `AdminIncidentsPanel.jsx` rely on `<tr onClick>` without keyboard focus/key handlers. M4 portal UIs still need interactive Chrome E2E & responsive testing. |

---

## 10. Database & Migration Findings

Verified strictly on a read-only temporary copy of [sern.db](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/sern.db) + isolated migration temp DB:
- **Integrity & Constraints**: `PRAGMA integrity_check` = `ok`; `PRAGMA foreign_key_check` = `[]`; `alembic_version` = `0005_m4_hospital_handover_fields`.
- **Table Counts in `backend/sern.db`**: `users: 8`, `hospitals: 6`, `ambulances: 1`, `accidents: 1`, `emergencies: 1`, `assignments: 1`, `route_info: 1`, `notifications: 1`, `incidents: 0`, `incident_media: 0`, `incident_events: 0`, `hospital_capacity_history: 0`, `audit_logs: 0`.
- **Anomalies Checked (Passed)**: `0` orphaned assignments, `0` orphaned incidents, `0` duplicate ambulance/hospital codes, `0` negative/overflow bed counts, `0` invalid statuses, `0` inverted timestamps.
- **Full Migration Round-Trip**: Executed `upgrade head -> downgrade 0004 -> downgrade 0003 -> downgrade 0002 -> downgrade 0001 -> downgrade base -> upgrade head` on isolated SQLite DB — all 7 Alembic commands exited `0`.
- **Pre-M4 Legacy Row Findings**:
  1. `emergencies.id=1` (`status='AT_SCENE'`, `hospital_id=5`) was created prior to migration `0005` and carries backfilled `hospital_acceptance_status='NOT_ASSIGNED'`; `HospitalPortal` and `HandoverService` expect `PENDING_ACCEPTANCE` or `ACCEPTED`.
  2. `users` IDs `1–3` (`Ambulance Staff`) have `ambulance_id=None`, and `backend/sern.db` holds only 1 ambulance (occupied on Emergency #1) and 0 persisted Admin/Hospital DB users outside env demo accounts.

---

## 11. Full Automated Verification Results

Executed cleanly during this audit after all M4 work with zero edits:

1. **Backend Test Suite (`python -m pytest backend/tests -v`)**:
   - **Result**: **118 passed, 0 failed, 0 skipped, 1 warning (`StarletteDeprecationWarning`)** in `157.29s`.
   - **Coverage**: `test_accidents.py` (9), `test_ambulances.py` (5), `test_auth_and_reset.py` (7), `test_database.py` (1), `test_demo_staff_auth.py` (12), `test_dispatch.py` (5), `test_emergencies.py` (6), `test_health.py` (2), `test_hospitals.py` (3), `test_m1_security_and_audit.py` (19), `test_m2_incidents_and_ml_advisory.py` (7), `test_m3_fleet_hospitals_assignments.py` (6), `test_m4_routing_dispatch_handover_analytics.py` (8), `test_ml_service.py` (4), `test_notifications.py` (1), `test_routing.py` (2), `test_traffic.py` (4) + parametrized cases = 118 collected/passed.
2. **Frontend Lint (`cd frontend; npm run lint -- --max-warnings=0`)**:
   - **Result**: Exit code `0` (**0 errors, 0 warnings**).
3. **Frontend Production Build (`cd frontend; npm run build`)**:
   - **Result**: Exit code `0`, **2,340 modules transformed**, `dist/index.html` (`1.53 kB`), `dist/assets/index-CHNHUR1f.css` (`57.32 kB`), `dist/assets/index-BKwjzfTm.js` (`1,050.41 kB` / `297.44 kB` gzip; Rollup chunk-size notice emitted).
4. **API & OpenAPI Surface Check**:
   - **Result**: **78 OpenAPI paths** + WebSocket `/api/ws` loaded cleanly.

---

## 12. Production Deployment Blockers

1. **Upgrade password hashing** from static-salted SHA-256 to per-user salted Argon2id / bcrypt / PBKDF2 (`auth.py`).
2. **Enforce strict scoping & M4 handover gates across (or retire) legacy `/api/*` endpoints** (`emergencies.py`, `ambulances.py`, `hospitals.py`, `notifications.py`, `routing.py`, `traffic.py`, `accident_service.py`).
3. **Scope WebSocket event broadcasts by user/role/unit/hospital ownership** instead of global broadcasts containing reporter PII (`websocket_manager.py`, `ws.py`), and move away from URL query-string bearer tokens where feasible.
4. **Fix `backend/Dockerfile`** to copy `AccidentDetectionML/ml_module` and ML requirements so containerized startup loads `AccidentPredictor`.
5. **Provision production runtime configuration**: `APP_ENV=production`, `DEBUG=False`, `JWT_REQUIRE_CONFIGURED=True` with high-entropy `JWT_SECRET`, `DEMO_STAFF_LOGIN_ENABLED=False`, explicit `CORS_ORIGINS`, HTTPS/TLS termination, PostgreSQL + PostGIS (instead of single-file SQLite), and API rate limiting.
6. **Enforce database-level append-only triggers/permissions on `audit_logs`** and delete-cleanup for disk media if reset/purge operations are kept.

---

## 13. Remaining Known Limitations

1. **OSM Graph Coverage & Fidelity**: `bengaluru_osm_graph.json` models 20 arterial nodes / 36 undirected edges (no one-way rules, up to 8 km off-network Haversine snap connector, static assumed `30 km/h` connector & free-flow speeds, no live Overpass graph ingestion yet).
2. **External Messaging Gateways**: Twilio SMS, Fast2SMS, SMTP, and FCM remain simulated (`is_simulated=True`) until live provider credentials are configured.
3. **Manual Browser E2E Not Yet Executed for M4 Portals**: Automated testing covers backend APIs, linting, and Vite compilation, not live Chrome interaction across the 4 M4 portals.
4. **Pre-Existing Dev DB Legacy Row (`emergencies.id=1`)**: Holds `hospital_acceptance_status='NOT_ASSIGNED'` with `hospital_id=5`; needs data reconciliation or migration backfill if preserved in a live environment.
5. **Client-Side Auth Token Storage & Bundle Size**: `localStorage` JWT persistence and monolithic `1.05 MB` JS bundle need hardening/splitting before wide production rollout.

---

## 14. Prioritized Remediation Plan

| Priority | Action Item | Target File(s) |
|---|---|---|
| **P0 (Critical Pre-Deploy)** | Upgrade `hash_password`/`verify_password` to per-user salted Argon2id/bcrypt with transparent rehash on login | `backend/app/routes/auth.py` |
| **P0 (Critical Pre-Deploy)** | Deprecate or harden legacy `/api/emergencies/*`, `/api/notifications`, `/api/ambulances/*`, `/api/hospitals`, `/api/routing/*`, `/api/traffic/*` to match `/api/v1/*` ownership, OSM routing, and handover gates | `backend/app/routes/emergencies.py`, `ambulances.py`, `hospitals.py`, `notifications.py`, `routing.py`, `traffic.py`, `accident_service.py` |
| **P0 (Critical Pre-Deploy)** | Filter WebSocket broadcasts per connected connection's `role`, `sub`, `ambulance_id`, and `hospital_id` | `backend/app/services/websocket_manager.py`, `backend/app/routes/ws.py` |
| **P0 (Critical Pre-Deploy)** | Fix `backend/Dockerfile` (`COPY AccidentDetectionML/ml_module` + deps), set production env (`DEBUG=False`, `JWT_REQUIRE_CONFIGURED=True`, strict CORS, `DEMO_STAFF_LOGIN_ENABLED=False`, PostgreSQL) | `backend/Dockerfile`, `backend/.env` (deployment env) |
| **P1 (High Operational)** | Add rate limiting middleware (`slowapi` / reverse-proxy limits) on auth, reporting, Overpass, and exports | `backend/app/main.py`, `backend/requirements.txt` |
| **P1 (High Operational)** | Add DB-level `audit_logs` `BEFORE UPDATE`/`BEFORE DELETE` triggers in Alembic + lock/invalidate deleted-user numeric tokens in `_resolve_authenticated_user` | `backend/alembic/versions/*`, `backend/app/routes/auth.py` |
| **P1 (High Operational)** | Reconcile legacy `emergencies.id=1` (`hospital_acceptance_status` backfill when `hospital_id IS NOT NULL` & active) | New Alembic data migration (`0006`) |
| **P2 (Reliability & UX)** | Add `threading.Lock` on `OSMRoutingService` cache, real Overpass graph builder or stricter snap radius, plus `extracted_at` staleness check | `backend/app/services/osm_routing_service.py` |
| **P2 (Reliability & UX)** | Preserve `HospitalPortal.jsx` `capForm` unsaved edits during WS refreshes, add `assign-staff` UI & keyboard table row support, code-split Leaflet/Recharts with `React.lazy`, remove dead `AuthenticatedPreview.jsx` & `otp_service.py`, sync `FeaturesSection.jsx` & `backend/README.md` | `frontend/src/components/portal/*`, `frontend/vite.config.js`, `FeaturesSection.jsx`, `backend/README.md` |
| **P2 (Verification Gate)** | Execute interactive real-browser Chrome Playwright/DevTools verification of all 4 M4 portals + light/dark/mobile views before staging sign-off | Manual / Chrome E2E verification |
