# SERN2 — M8 Production Readiness Audit & Hardening Report

**Project:** SERN2 (`C:\Users\ISITA\OneDrive\Desktop\SERN2`)  
**Scope:** Full production-readiness audit, remediation, and verification (original `SERN` repository and `AccidentDetectionML/models/accident_detection_final.pkl` untouched).

---

## Final Production-Readiness Verdict: **NOT READY**

**Rationale:** All confirmed code-level Critical and High findings in configuration, CORS, JWT validation, health redaction, PostgreSQL savepoint recovery, `Seed`/`create_all()` worker safety, `token_version` propagation, `.dockerignore`, Dockerfiles, and Nginx reverse-proxy/WebSocket configuration have been remediated and verified via host automated tests (`140 passed`, `eslint` `0` errors, `vite build` clean, SQLite `PRAGMA integrity_check = ok`, Alembic `0009_m7_user_token_version (head)`, `ml_service.is_available = True`).  
However, **Docker (`docker` / `docker compose`) and PostgreSQL (`psql`) are not installed in this Windows environment**, so live `docker build`, container startup/healthchecks, live Nginx SPA + WebSocket proxying, and live PostgreSQL `alembic upgrade head` execution remain **unverified at runtime**. Per production-readiness gates, deployment cannot be declared `READY` until those runtime targets are executed in a Docker + PostgreSQL staging/CI environment.

---

## 1. Findings & Severity

| ID | Severity | Finding | Status |
|---|---|---|---|
| `CFG-01` | **CRITICAL** | No eager fail-closed startup validation when `APP_ENV=production` (`DEBUG`, SQLite, wildcard CORS, `DEMO_STAFF_LOGIN_ENABLED`, `RATE_LIMIT_ENABLED`, `JWT_SECRET`). | **FIXED** |
| `CFG-02` | **HIGH** | Mixed wildcard CORS (`["http://localhost:3000", "*"]`) bypassed `is_wildcard`, enabling `allow_credentials=True` alongside `"*"`. | **FIXED** |
| `CFG-03` | **HIGH** | `JWT_SECRET` validated lazily without minimum length (`>= 32` chars) or weak-placeholder rejection. | **FIXED** |
| `DCK-01` | **CRITICAL** | Missing `.dockerignore` allowed `.env`, `sern.db`, `backups/`, `uploads/`, and `tests/` into container images. | **FIXED** |
| `DCK-02` | **CRITICAL** | `backend/Dockerfile` omitted `AccidentDetectionML/ml_module`, breaking `AccidentPredictor` imports in containers. | **FIXED** |
| `DCK-03` | **HIGH** | `backend/Dockerfile` ran as `root` and lacked `HEALTHCHECK`; no `frontend/Dockerfile`, `frontend/nginx.conf` (SPA fallback + `/api/ws` WS upgrade), or `docker-compose.yml` existed. | **FIXED** |
| `DB-01` | **HIGH** | `SpatialService` PostGIS fallback lacked savepoint isolation (`db.begin_nested()`), risking `InFailedSqlTransaction` on PostgreSQL without PostGIS. | **FIXED** |
| `DB-02` | **HIGH** | `main.py` unconditionally called `Base.metadata.create_all()` in production and `seed_database_if_empty()` lacked `IntegrityError` race handling. | **FIXED** |
| `CFG-04` | **MEDIUM** | `/api/health` leaked raw DB exceptions regardless of `DEBUG`; Swagger `/docs`, `/redoc`, `/openapi.json` stayed mounted in production. | **FIXED** |
| `CFG-05` / `DB-06` | **MEDIUM** | `assemble_db_url` did not URL-encode `POSTGRES_USER`/`POSTGRES_PASSWORD`; `backend/.env.example` referenced stale MySQL (`pymysql`). | **FIXED** |
| `DB-04` | **MEDIUM** | Alembic `0002` passed a raw JSON string to `hospitals.facilities` instead of typed `sa.JSON()` `bindparam`. | **FIXED** |
| `DCK-04` | **MEDIUM** | `backend/requirements.txt` left `joblib`, `numpy`, and `pandas` unpinned/unbounded relative to `AccidentDetectionML/requirements.txt`. | **FIXED** |
| `AUTH-01` | **MEDIUM** | `auth.py` excluded `demo_emails` even when `DEMO_STAFF_LOGIN_ENABLED=False`, and omitted `"tv"` (`token_version`) from demo-staff and citizen login JWTs. | **FIXED** |
| `DB-03` | **MEDIUM** | Incident media uploads use local disk (`UPLOAD_DIR=uploads`). Persistent shared volume (`sern_uploads` in `docker-compose.yml`) mitigates single-node restarts; multi-replica scaling still requires S3/object storage. | **MITIGATED (Single-Node) / OUTSTANDING (Multi-Node)** |
| `DB-05` | **MEDIUM** | `AuditLog` immutability enforced at SQLAlchemy ORM level; DB-level triggers/role restrictions must be applied on target PostgreSQL instance. | **OUTSTANDING (Infra)** |
| `ML-01` | **LOW** | `AccidentPredictor()` uses `AccidentDetectionML/models/accident_detection_final.pkl` directly rather than `settings.ML_MODEL_PATH` (`AccidentDetectionML` kept unmodified). | **DOCUMENTED** |

---

## 2. Fixes Implemented

- **`backend/app/config.py`**:
  - Added `validate_jwt_secret_value()` (`>= 32` chars, rejects known weak placeholders).
  - Added `@model_validator(mode="after") validate_production_settings()` failing closed when `APP_ENV=production` if `DEBUG=True`, `DEMO_STAFF_LOGIN_ENABLED=True`, `RATE_LIMIT_ENABLED=False`, `DATABASE_URL` is empty or `sqlite*`, `CORS_ORIGINS` is empty or contains `"*"`, or `JWT_SECRET` fails strength validation.
  - Percent-encoded `POSTGRES_USER` and `POSTGRES_PASSWORD` with `urllib.parse.quote_plus`.
- **`backend/app/routes/auth.py`**:
  - Enforced `validate_jwt_secret_value()` inside `get_jwt_secret()` in strict/production mode.
  - Applied `demo_emails` exclusion only when `DEMO_STAFF_LOGIN_ENABLED is True`.
  - Embedded `"tv": user.token_version or 0` in citizen and demo-staff JWTs.
- **`backend/app/main.py` & `backend/app/routes/health.py`**:
  - Fixed mixed-wildcard CORS check (`any(str(o).strip() == "*" for o in origins)`).
  - Disabled `/docs`, `/redoc`, and `/openapi.json` when `APP_ENV=production` and `not DEBUG`.
  - Skipped `Base.metadata.create_all()` when `APP_ENV=production`.
  - Redacted `/api/health` DB exception details to `"unavailable"` when `not DEBUG`.
- **`backend/app/services/spatial_service.py` & `backend/app/database/seed.py` & `backend/alembic/versions/0002_phase2_core_schema.py`**:
  - Wrapped PostGIS queries in `with db.begin_nested():` savepoints before Haversine fallback.
  - Handled `IntegrityError` cleanly in `seed_database_if_empty()`.
  - Typed `facilities` backfill parameter with `sa.bindparam("fac", type_=sa.JSON())` in `0002`.
- **Docker & Nginx Packaging**:
  - Created `.dockerignore` excluding `.env`, `*.db`, `backend/backups/`, `backend/uploads/`, `backend/tests/`, `node_modules/`, `dist/`, and `*.md`.
  - Hardened `backend/Dockerfile` (`COPY AccidentDetectionML/ml_module`, non-root `USER sern`, `HEALTHCHECK` against `/api/health`, `--proxy-headers`), pinned `joblib==1.6.0` and bounded `numpy`/`pandas` in `backend/requirements.txt`.
  - Created `frontend/nginx.conf` (`try_files $uri $uri/ /index.html;`, `/api/` proxy with `client_max_body_size 30m;`, `/api/ws` WebSocket upgrade headers), `frontend/Dockerfile`, and `docker-compose.yml` (`postgres:16-alpine`, `alembic upgrade head && uvicorn ...`, `frontend`).
  - Cleaned `backend/.env.example` (removed `"*"` from `CORS_ORIGINS`, replaced MySQL comment with PostgreSQL).
- **Regression Tests**:
  - Added `backend/tests/test_m8_production_readiness.py` and updated `test_jwt_secret_configuration_enforced_in_strict_mode` in `backend/tests/test_m1_security_and_audit.py`.

---

## 3. Test Commands & Actual Results

| Check | Command | Actual Result |
|---|---|---|
| **Backend full test suite** | `cd backend; python -m pytest -q` | **PASSED**: `140 passed, 1 warning in 97.59s` (`StarletteDeprecationWarning` on `httpx`) |
| **Frontend lint** | `cd frontend; npm run lint` | **PASSED**: `eslint .` exited `0` |
| **Frontend Vite build** | `cd frontend; npm run build` | **PASSED**: `2350 modules transformed`, built in `1m 25s` |
| **Alembic migration head** | `cd backend; python -m alembic current` | **PASSED**: `0009_m7_user_token_version (head)` |
| **SQLite integrity & preserved records** | `cd backend; python -c "import sqlite3; ..."` | **PASSED**: `integrity: ok`; `hospitals: 7`; `staff: [(11, 'hosp@sern.com', 1, 'HOSP-BLR-01', 1), (12, 'sparsh@sern.com', 3, 'HOSP-BLR-03', 1)]` |
| **ML model loading** | `cd backend; python -c "from app.services.ml_service import ml_service; print('ml_available:', ml_service.is_available)"` | **PASSED**: `ml_available: True` |
| **Docker build & compose** | `docker --version; docker compose version` | **NOT RUN (Unavailable)**: `docker` CLI not installed on host |
| **PostgreSQL live execution** | `psql --version` | **NOT RUN (Unavailable)**: `psql` / PostgreSQL server not installed on host (savepoint recovery tested via mocked SQL failure in pytest) |
| **E2E browser against Nginx/PG stack** | — | **NOT RUN**: Requires containerized Nginx + PostgreSQL runtime |

---

## 4. Remaining Deployment Blockers

1. **Container Build & Smoke Verification**: Run `docker compose build` and `docker compose up -d` in an environment with Docker Engine to verify `backend/Dockerfile`, `frontend/Dockerfile`, `HEALTHCHECK` status, Nginx SPA routing, and `/api/ws` WebSocket upgrades.
2. **Live PostgreSQL Migration & Runtime Verification**: Execute `alembic upgrade head` and run `pytest` / smoke requests against a real PostgreSQL 16 instance (both with and without PostGIS).
3. **Production Infrastructure Controls**:
   - Provide strong `POSTGRES_PASSWORD` and `>= 32`-character random `JWT_SECRET` via secret manager/environment.
   - Configure `RATE_LIMIT_BACKEND=redis` + `RATE_LIMIT_REDIS_URL` (and sticky sessions or Redis pub/sub) before scaling backend workers beyond 1 process.
   - Move `uploads/` to durable shared/object storage if deploying across multiple API nodes, and apply PostgreSQL append-only triggers on `audit_logs`.
