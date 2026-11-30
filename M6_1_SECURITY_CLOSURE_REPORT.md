# M6.1 — WebSocket Authentication Closure & Warning Audit Report

**Project:** SERN2 (`C:\Users\ISITA\OneDrive\Desktop\SERN2`)  
**Completion Date:** 2026-11-27  
**Status of Finding S-04:** **FIXED** (long-lived JWT query-string authentication is retired; single-use short-lived CSPRNG WebSocket ticket flow is implemented and verified end to end across backend and frontend).

---

## 1. WebSocket Ticket Architecture

Replaced legacy `/api/ws?token=<JWT>` browser authentication with a short-lived, single-use ticket exchange over authenticated HTTP/HTTPS:

```text
Browser Portal (useOperationsSocket.js)          SERN2 Backend (ws.py + ws_ticket_service.py)
  |                                                  |
  |-- POST /api/ws/ticket (Authorization: Bearer) -->|  1. Validate active JWT user + DB role snapshot
  |                                                  |  2. Rate-limit ticket requests (30 / 60s)
  |                                                  |  3. Mint 256-bit secrets.token_urlsafe(32) ticket
  |<-- 201 Created { ticket, expires_in_seconds } ---|  4. Store sha256(ticket) -> claims + monotonic TTL (30s)
  |                                                  |
  |-- WebSocket Upgrade: /api/ws?ticket=<ticket> --->|  5. Reject any "?token=" query param (close 1008)
  |                                                  |  6. Atomically pop sha256(ticket) under Lock / GETDEL
  |                                                  |  7. Check expiry, cross-user mismatch, live User.is_active
  |<== 101 Switching Protocols / Scoped Events =====>|  8. Deliver per-connection RBAC/resource-filtered frames
```

### Core Components Added / Updated
- **Ticket Service** ([ws_ticket_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ws_ticket_service.py)): Generates 256-bit CSPRNG opaque tickets (`secrets.token_urlsafe(32)`), stores only SHA-256 digests (`_hash_ticket`), binds server-derived identity/role claims (`sub`, `email`, `role`, `name`, `credential_id`, `ambulance_id`, `hospital_id`), enforces `WS_TICKET_TTL_SECONDS = 30` (bounded 5–120s), and supports optional Redis `SETEX` / `GETDEL` when `RATE_LIMIT_BACKEND="redis"` (requiring no persistent DB schema migration).
- **WebSocket Routes** ([ws.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ws.py)):
  - Added `POST /api/ws/ticket` (`201 Created`) protected by `require_authenticated_user`, rate limiting (`RATE_LIMIT_WS_TICKET_MAX = 30` per `60s`), `Cache-Control: no-store` / `Pragma: no-cache`, and strict `WSTicketRequest` (`extra="forbid"`) rejecting any client-supplied identity/role override (`422`).
  - Preserved non-browser `Authorization: Bearer <jwt>` HTTP header authentication on `/api/ws`.
- **Configuration** ([config.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py)): Added `WS_TICKET_TTL_SECONDS`, `RATE_LIMIT_WS_TICKET_MAX`, and `RATE_LIMIT_WS_TICKET_WINDOW_SECONDS`.

---

## 2. Authentication, Replay & Privacy Protections

1. **Server-Derived Identity**: Ticket claims are computed exclusively from the validated server session (`require_authenticated_user` + fresh DB lookup in `_resolve_ws_user_snapshot`), never from request parameters or payloads.
2. **Atomic Single-Use & Replay Prevention**: `WSTicketService.consume_ticket` atomically removes (`dict.pop` under `threading.Lock` or Redis `GETDEL`) the SHA-256 ticket entry on the very first validation attempt. Reused, expired, or mismatched tickets are permanently burned and cannot be replayed.
3. **Cross-User Ticket Protection**: If an HTTP `Authorization: Bearer` header accompanies `?ticket=...`, `ws.py` verifies exact `sub` and `role` parity before handshake completion and burns the ticket on mismatch (`1008 Policy Violation`).
4. **Live Deactivation Check**: `_resolve_ws_user_snapshot` re-checks `User.is_active` and authoritative unit/hospital bindings from DB at upgrade time, closing deactivated accounts with `1008` even if an unexpired ticket was issued prior to deactivation.
5. **Log Hygiene**: Neither raw tickets nor raw JWTs are stored in memory in plaintext (`sha256` digests only) or emitted to application logs.
6. **Per-Connection Event Isolation Preserved**: `ConnectionManager` ([websocket_manager.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/websocket_manager.py)) continues enforcing role/user/ambulance/hospital filtering and citizen PII redaction on every transmitted event.

---

## 3. Frontend Migration & Legacy Query-Token Retirement

- **Auth Client** ([authService.js](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/authService.js)): Added `issueWebSocketTicket(token, signal)` calling `POST /api/ws/ticket` with the JWT strictly in the `Authorization: Bearer` header.
- **Socket Hook** ([useOperationsSocket.js](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/hooks/useOperationsSocket.js)):
  - Removed `buildWebSocketUrl(token)` (`?token=...`) and replaced it with `buildWebSocketTicketUrl(ticket)` (`/api/ws?ticket=...`).
  - Before establishing each WebSocket connection and on each backoff reconnect, requests a fresh single-use ticket using an `AbortController` and stops retrying on `401`/`403`/WS close `1008`.
- **Legacy `?token=` Retired**: Verified zero remaining `?token=` references across `frontend/src/`. In [ws.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ws.py), any WebSocket upgrade request carrying a `token` query parameter (including valid signed JWTs) or a JWT-shaped `ticket` containing `.` is immediately rejected with `1008 Policy Violation`.

---

## 4. WebSocket Security & Isolation Test Evidence

Verified across updated [test_ambulances.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_ambulances.py), [test_m1_security_and_audit.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m1_security_and_audit.py), and [test_m6_security_remediation.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m6_security_remediation.py) (`test_s04_websocket_per_connection_isolation_and_deactivation` and `test_m6_1_ws_ticket_auth_replay_cross_user_and_logging`):

- Valid single-use ticket connection and fresh-ticket disconnect/reconnect flow.
- Expired ticket rejection (plus burn-on-attempt so clock/state rewind still rejects).
- Single-use enforcement and replay rejection (`WebSocketDisconnect` on second attempt).
- Cross-user ticket + mismatched Bearer header rejection and burn-on-attempt.
- Spoofed identity/role body (`422`) and unauthenticated `/api/ws/ticket` (`401`) rejection.
- Inactive user rejection even with an already-issued ticket (`WebSocketDisconnect`).
- Non-browser `Authorization: Bearer` WS handshake support preserved.
- Concurrent 7-role WebSocket suite verifying citizen isolation, ambulance unit isolation, hospital isolation, admin visibility, reporter PII redaction, and live mid-session deactivation cutoff.
- Retired `?token=<valid-JWT>` and JWT-as-ticket rejection verified; `caplog` and frontend source scan confirm absence of tickets and JWTs in application logs and frontend WebSocket URLs.

---

## 5. Backend Warning Audit & Remediation (`274 -> 1`)

### Full Classification of Previously Observed `274` Warnings

| Warning # / Count | Category | Source File & Line | Type | Disposition | Remediation / Rationale |
|---|---|---|---|---|---|
| **273 warnings** (`19` in `test_auth_and_reset.py`, `94` in `test_demo_staff_auth.py`, `12` in `test_m1_security_and_audit.py`, `38` in `test_m2_incidents_and_ml_advisory.py`, `6` in `test_m3_fleet_hospitals_assignments.py`, `24` in `test_m4_routing_dispatch_handover_analytics.py`, `80` in `test_m6_security_remediation.py`) | `DeprecationWarning`: *"The default datetime adapter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes"* | `sqlalchemy/engine/default.py:1192` triggered from [rate_limiter.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/rate_limiter.py) lines `89–106` & `138–141` | **Deprecation (Actionable App Code)** | **FIXED (Zero remaining)** | `DatabaseRateLimitBackend.increment` bound untyped Python `datetime` values (`expires_at`, `updated_at`, `cutoff`) onto raw SQL `text(...)` statements, bypassing SQLAlchemy's SQLite `DateTime` processor. Added explicit `.bindparams(bindparam(..., type_=DateTime()))` so SQLAlchemy formats ISO timestamps cleanly across both SQLite and PostgreSQL without warning suppression or behavioral change. |
| **1 warning** | `StarletteDeprecationWarning`: *"Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead."* | `fastapi/testclient.py:1` (third-party installed FastAPI/Starlette package import) | **Deprecation (Third-Party Test Harness Library)** | **Safely Deferred (Retained Transparently)** | Emitted once on `from fastapi.testclient import TestClient` inside site-packages because Starlette transitions from `httpx` to `httpx2`. Not suppressed in `pytest.ini`/CLI; safely deferred until upgrading FastAPI/Starlette/`httpx2` together. |

---

## 6. Full Regression Verification Results

All automated checks passed after the final code/test edits:

1. **Backend Test Suite (`Set-Location backend; python -m pytest tests -v --tb=short -r w`)**:
   - **Result**: **`124 passed`**, `0 failed`, `0 skipped`, **`1 warning`** (`StarletteDeprecationWarning` only) in `169.50s`.
   - Zero SQLite datetime deprecation warnings remain.
2. **Frontend Lint (`Set-Location frontend; npm run lint -- --max-warnings=0`)**:
   - **Result**: Exit code `0` (`0` errors, `0` warnings).
3. **Frontend Production Build (`npm run build`)**:
   - **Result**: Exit code `0`, `2,340 modules transformed`, built in `1m 5s` (`dist/index.html`, `dist/assets/index-CHNHUR1f.css`, `dist/assets/index-D2qw4-cI.js`).
4. **Live Database & Migration Integrity (`backend/sern.db`)**:
   - `PRAGMA integrity_check`: `ok`
   - `alembic_version`: `0006_m6_rate_limit_table` (no unnecessary M6.1 DB migration introduced)
   - Preserved operational records: `8` users, `6` hospitals, `1` ambulance.
5. **M6 Security Baseline Reconfirmed**: Argon2id hashing + transparent SHA-256 login migration, anti-enumeration `401`, multi-worker DB rate limiting (`429`), fail-closed legacy scoping, retired `410` endpoints, and WebSocket privacy isolation all passed in the same final run.

---

## 7. Remaining Limitations (Unchanged from M6 / Pre-M7 Scope)

- **Multi-Worker WS Ticket Storage**: Without Redis configured (`RATE_LIMIT_BACKEND="redis"` + `RATE_LIMIT_REDIS_URL`), in-memory `WSTicketService` tickets are process-local and require either single-worker execution, sticky-session load balancing on `/api/ws/ticket` + `/api/ws`, or enabling the Redis backend in multi-worker production deployments.
- **Unchanged M5 Deployment Items Deferred Beyond M6.1**: Production `.env` hardening (`S-07`), PostgreSQL DB-level `audit_logs` triggers/`REVOKE` (`S-08`), client `localStorage` bearer persistence (`S-09`), Dockerfile `ml_module` packaging, and interactive Chrome browser verification of the M4 portals remain for M7/pre-deployment sign-off.
