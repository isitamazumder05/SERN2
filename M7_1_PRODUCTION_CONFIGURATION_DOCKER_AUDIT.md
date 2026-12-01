# M7.1 — Production Configuration & Docker Readiness Audit (READ-ONLY)

**Project:** SERN2 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Audit Mode:** Strictly read-only static inspection (zero project source files, `.env` files, database tables/migrations, dependencies, containers, or ML artifacts modified; original `SERN` repository untouched).  
**Audit Date:** 2026-11-27  

---

## 1. Executive Summary

SERN2 has completed M1–M6.1 application development and security remediation (latest verified baseline prior to this read-only audit: `124` passing backend tests with `1` documented third-party warning, `0`-warning ESLint, Vite production bundle across `2,340` modules, SQLite `PRAGMA integrity_check = ok`, Alembic head `0006_m6_rate_limit_table`, and **S-04 WebSocket ticket closure verified**).

However, **SERN2 is NOT YET READY for containerized production deployment**. Static inspection identified critical and high-severity packaging, configuration, and PostgreSQL compatibility blockers that must be resolved in M7.1 implementation before deploying outside local development:

| Audit Domain | Verdict | Key Highlights |
|---|---|---|
| **Repository Safety & State** | **VERIFIED** | Strictly inside `SERN2`, branch `main` at `0a3ac63`; zero M7.1 edits (`M7_1_PRODUCTION_CONFIGURATION_DOCKER_AUDIT.md` is the sole created file). |
| **Production Configuration** | **FAILED** | Unsafe defaults (`DEBUG=True`, wildcard CORS, lazy/unvalidated `JWT_SECRET`); mixed wildcard CORS breaks `allow_credentials`; unauthenticated `/api/health` leaks raw DB exceptions; Swagger `/docs` left enabled. |
| **Docker Packaging** | **FAILED** | Missing `.dockerignore` allows bundling `.env`, `sern.db`, `backups/`, and tests; `Dockerfile` omits `AccidentDetectionML/ml_module`, runs as `root`, lacks `HEALTHCHECK`, and leaves ML deps mostly unpinned. |
| **Database & Persistence** | **VERIFIED WITH LIMITATIONS / FAILED** | SQLite works locally (`0001`–`0006` verified), but PostgreSQL without PostGIS triggers `InFailedSqlTransaction` abort in `SpatialService`; `0002` JSON backfill bind risks `DatatypeMismatch`; `Base.metadata.create_all` races across workers; `uploads/` uses ephemeral local disk. |
| **ML Runtime Compatibility** | **VERIFIED WITH LIMITATIONS** | Binary 29-feature Random Forest pipeline remains strictly advisory and degrades gracefully when unavailable, but breaks in current `Dockerfile` (`ml_module` omitted) and `AccidentPredictor` ignores `settings.ML_MODEL_PATH`. |
| **M1–M6.1 Security Preservation** | **VERIFIED** | Argon2id + transparent SHA-256 upgrade, anti-enumeration `401`, fail-closed RBAC & scoping, DB-backed multi-worker rate limiting, single-use WS tickets, and non-mutating dispatch simulation all remain statically intact. |

---

## 2. Repository Safety Confirmation

Verified via non-mutating Git and filesystem inspection:
- **Current Working Directory & Repo Top-Level**: `C:\Users\ISITA\OneDrive\Desktop\SERN2` (`C:/Users/ISITA/OneDrive/Desktop/SERN2`).
- **Git Branch & HEAD**: `main` at commit `0a3ac63 chore: initialize SERN 2.0`.
- **Original `SERN` Repository**: Completely untouched and unaccessed.
- **Working Tree State (`git status --short`)**: Contains only M1–M6.1 tracked modifications (`M` across backend config/routes/models/services/tests and `backend/.env.example`, `backend/.gitignore`, `backend/requirements.txt`) plus M1–M6.1 untracked directories/files (`alembic/`, `app/data/`, v1 models/routes/schemas/services/utils, M1–M6.1 test suites, `frontend/`, and `M5_FINAL_AUDIT_REPORT.md`, `M6_SECURITY_REMEDIATION_REPORT.md`, `M6_1_SECURITY_CLOSURE_REPORT.md`).
- **Gitignore Verification (`git check-ignore`)**: `backend/.env` (`backend/.gitignore:12`), `backend/sern.db` (`backend/.gitignore:7`), `backend/backups/sern.db.pre_m6.bak` (`backend/.gitignore:27`), and `frontend/.env` (`frontend/.gitignore:13`) are ignored by Git.
- **ML Model & Database Untouched**: Zero commands modified `AccidentDetectionML/models/accident_detection_final.pkl`, `backend/sern.db`, Alembic state, installed packages, or `.env` files.

---

## 3. Production Configuration Findings

### `CFG-01` — No Eager Production Startup Guardrails (`DEBUG`, CORS, SQLite, Demo Login, Rate Limiting)
- **Severity**: **CRITICAL**
- **What is wrong**: [config.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py) defaults to `APP_ENV="development"` (`L12`), `DEBUG=True` (`L13`), `CORS_ORIGINS=["*"]` (`L20`), `JWT_SECRET=""` (`L59`), `JWT_REQUIRE_CONFIGURED=False` (`L61`), `RATE_LIMIT_ENABLED=True`, and `DEMO_STAFF_LOGIN_ENABLED=False` (`L94`), with **no startup validation** (`model_validator(mode="after")`) enforcing safe values when `APP_ENV.lower() == "production"`.
- **Why it matters**: Setting `APP_ENV=production` without remembering every secondary flag permits the server to boot with `DEBUG=True` (exposing raw exception strings at [main.py:93-94](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L93-L94)), wildcard CORS, SQLite single-file DB ([config.py:120](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L120)), disabled rate limiting, or active demo staff login accounts.
- **Evidence**: [config.py:11-29, 59-95, 105-141](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L11-L141); [main.py:90-98](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L90-L98).
- **Recommended correction**: Add a Pydantic `@model_validator(mode="after")` on `Settings` that fails closed at startup whenever `APP_ENV.lower() == "production"` if: `DEBUG is True`, `"*"` is in `CORS_ORIGINS` (or non-HTTPS/localhost origins unless explicitly opted in), `DEMO_STAFF_LOGIN_ENABLED is True`, `RATE_LIMIT_ENABLED is False`, or `DATABASE_URL.startswith("sqlite")`.
- **Required before production**: **Yes**.

### `CFG-02` — Mixed Wildcard CORS Bypass Enables `allow_credentials=True` with `"*"`
- **Severity**: **HIGH**
- **What is wrong**: [main.py:78](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L78) checks `is_wildcard = origins == ["*"] or (len(origins) == 1 and origins[0] == "*")` and sets `allow_credentials=False if is_wildcard else True` (`L82`). When `"*"` appears alongside explicit origins — as directly illustrated in [backend/.env.example:14](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/.env.example#L14) (`CORS_ORIGINS=["http://localhost:3000","http://127.0.0.1:3000","*"]`) — `is_wildcard` evaluates to `False`, configuring `allow_credentials=True` alongside wildcard `"*"`.
- **Why it matters**: Combining `"*"` with credentials violates CORS security expectations, creates inconsistent browser enforcement across origins, and overly widens cross-origin access to bearer-authenticated endpoints if wildcard strings remain in `.env`.
- **Evidence**: [main.py:77-85](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L77-L85); [backend/.env.example:14](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/.env.example#L14).
- **Recommended correction**: Check `any(o == "*" for o in origins)` in `main.py` rather than `len(origins) == 1`; reject `"*"` entirely in `APP_ENV == "production"`, remove `"*"` from `.env.example` explicit origins list, and restrict `allow_methods` / `allow_headers` cleanly.
- **Required before production**: **Yes**.

### `CFG-03` — Lazy and Unbounded `JWT_SECRET` Validation
- **Severity**: **HIGH**
- **What is wrong**: [auth.py:33-42](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py#L33-L42) checks `JWT_SECRET` only inside `get_jwt_secret()` (invoked lazily during token signing/decoding at `L319` and `L332`), and accepts any non-empty whitespace-stripped string (`if configured:`), without validating minimum secret length/entropy (`>= 32` characters/bytes). Also [auth.py:27](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py#L27) generates a process-local `_EPHEMERAL_DEV_SECRET` outside production.
- **Why it matters**: A misconfigured production instance starts up cleanly and passes `/api/health`, only crashing with unhandled `RuntimeError` HTTP `500` when users attempt login; weak secrets (e.g., `"secret"` or `"test123"`) are trivially brute-forced via offline HMAC-SHA256 cracking.
- **Evidence**: [auth.py:27, 33-42, 310-345](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py#L27-L42); [config.py:59-61](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L59-L61).
- **Recommended correction**: Enforce `len(JWT_SECRET.strip()) >= 32` (and disallow known placeholder strings) at `Settings` initialization when `APP_ENV == "production"` or `JWT_REQUIRE_CONFIGURED=True`, failing fast before Uvicorn binds the socket.
- **Required before production**: **Yes**.

### `CFG-04` — Unauthenticated `/api/health` Raw Error Leak & Unconditional Swagger Docs
- **Severity**: **MEDIUM**
- **What is wrong**:
  1. [health.py:16-17](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/health.py#L16-L17) catches DB exceptions and returns `db_status = f"error: {str(exc)}"` in the unauthenticated `GET /api/health` response regardless of `DEBUG`.
  2. [main.py:64-73, 128-134](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L64-L73) always mounts `/docs`, `/redoc`, and `/openapi.json` without checking `APP_ENV` / `DEBUG`.
- **Why it matters**: Database driver exceptions often include hostnames, ports, usernames, database names, or internal schema names; public OpenAPI docs expose the full internal route surface in production.
- **Evidence**: [health.py:10-25](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/health.py#L10-L25); [main.py:64-73, 128-134](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L64-L73).
- **Recommended correction**: Log the DB health exception server-side and return generic `"unavailable"` in `/api/health` when `not settings.DEBUG`; pass `docs_url=None, redoc_url=None, openapi_url=None` on `FastAPI(...)` when `APP_ENV == "production"` and `not DEBUG`.
- **Required before production**: **Yes (Recommended hardening)**.

### `CFG-05` — Unescaped PostgreSQL Credentials in `assemble_db_url` & Dead `DB_ENGINE` Setting
- **Severity**: **MEDIUM**
- **What is wrong**: [config.py:117-118](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L117-L118) formats `f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{db_name}"` without `urllib.parse.quote_plus`, and [config.py:23](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L23) defines an unused `DB_ENGINE: str = "sqlite"` field.
- **Why it matters**: Strong auto-generated PostgreSQL passwords containing `@`, `:`, `/`, `?`, `#`, or `%` corrupt URL parsing; `DB_ENGINE` misleads operators into believing setting `DB_ENGINE=postgresql` enables PostgreSQL.
- **Evidence**: [config.py:22-29, 105-121](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L22-L121).
- **Recommended correction**: Percent-encode `user` and `password` with `quote_plus` and remove or validate `DB_ENGINE` cleanly.
- **Required before production**: **Yes** if using component `POSTGRES_*` env vars instead of full `DATABASE_URL`.

### `CFG-06` — Reverse-Proxy Client IP Handling for Rate Limiting
- **Severity**: **LOW**
- **What is wrong**: [rate_limiter.py:216-221](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/rate_limiter.py#L216-L221) uses `X-Forwarded-For` leftmost entry when `TRUST_PROXY_HEADERS=True` (`config.py:71`, default `False`).
- **Why it matters**: Keeping `False` behind a load balancer causes all users to share the proxy's source IP for `/register`/`/login`/`/ws/ticket` rate limits; setting `True` without trusted-proxy hops trusts client-forged `X-Forwarded-For` values.
- **Evidence**: [config.py:71](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L71); [rate_limiter.py:216-222](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/rate_limiter.py#L216-L222).
- **Recommended correction**: Add `TRUSTED_PROXY_IPS` / Uvicorn `--proxy-headers` validation when running behind a known ingress proxy.
- **Required before production**: **Conditional** (required when deploying behind Nginx/ALB/Cloudflare).

### `CFG-07` — External Messaging Gateways Safely Degrade to Simulated Mode
- **Severity**: **INFORMATIONAL**
- **Observation**: [config.py:31-49](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L31-L49) and `NotificationService` omit credentials by default and mark alerts `is_simulated=True`. Safe for staging/demo; live Twilio/SMTP/FCM keys are required in production if real external paging is desired.

---

## 4. Docker Findings

Inspected [backend/Dockerfile](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile) (`L1-26`), `backend/requirements.txt` (`L1-21`), `AccidentDetectionML/requirements.txt` (`L1-4`), and project root (no `.dockerignore`, no `docker-compose.yml`, no frontend `Dockerfile`/Nginx config present):

### `DCK-01` — Absent `.dockerignore` Leaks `.env`, `sern.db`, Backups & Dev Artifacts into Image
- **Severity**: **CRITICAL**
- **What is wrong**: There is **no `.dockerignore` file** in the repository root or `backend/`. Meanwhile [Dockerfile:20](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L20) executes `COPY backend /app/backend`.
- **Why it matters**: Any `docker build` run from a populated developer workspace copies `backend/.env` (containing local secrets/credentials), `backend/sern.db`, `backend/backups/*.bak` (historical user hashes and operational rows), `backend/uploads/`, `backend/.venv/`, `backend/tests/`, `.pytest_cache/`, and `__pycache__/` directly into immutable container image layers.
- **Evidence**: Absence of `.dockerignore` confirmed via filesystem search; [backend/Dockerfile:20](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L20).
- **Recommended correction**: Add a strict `.dockerignore` excluding `.env`, `.env.*` (except optional non-secret template), `*.db`, `*.sqlite*`, `backups/`, `uploads/`, `.venv/`, `tests/`, `.pytest_cache/`, `__pycache__/`, `node_modules/`, `dist/`, `.git/`, `*.md`.
- **Required before production**: **Yes (Critical blocker)**.

### `DCK-02` — `Dockerfile` Omits `AccidentDetectionML/ml_module` Inference Package
- **Severity**: **CRITICAL** (High functional/runtime blocker)
- **What is wrong**: [Dockerfile:19](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L19) runs `COPY AccidentDetectionML/models /app/AccidentDetectionML/models` without copying `AccidentDetectionML/ml_module` ([predictor.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/predictor.py), [feature_extraction.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/feature_extraction.py), `__init__.py`).
- **Why it matters**: Inside the container, `ml_service.py:10-12` appends `/app/AccidentDetectionML` to `sys.path`, and `ml_service.py:39` fails `ModuleNotFoundError: No module named 'ml_module'`. While unrelated API routes still boot (`MLService` degrades gracefully), `ml_model_loaded` becomes `False` and ML endpoints (`/api/accidents`, `/api/v1/ml/advisory`, `/api/v1/incidents/{id}/ml-advisory`) fail with `MLServiceError`.
- **Evidence**: [Dockerfile:19](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L19); [ml_service.py:9-12, 37-46](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ml_service.py#L9-L46); `AccidentDetectionML` file listing.
- **Recommended correction**: Add `COPY AccidentDetectionML/ml_module /app/AccidentDetectionML/ml_module` (keeping build context at repo root `SERN2`). Verify `ml_model_loaded: true` in container verification.
- **Required before production**: **Yes**.

### `DCK-03` — Container Runs as `root`, Lacks `HEALTHCHECK`, and Lacks Frontend Production Serve Config
- **Severity**: **HIGH**
- **What is wrong**:
  1. [Dockerfile:1-26](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L1-L26) contains no non-root `USER` setup (container processes execute as UID `0`).
  2. `curl` is installed at `Dockerfile:11`, but no `HEALTHCHECK` instruction is declared (`CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1`).
  3. Only port `8000` is exposed cleanly (`L24`), and no frontend `Dockerfile`/Nginx/proxy configuration exists to serve `frontend/dist` with SPA `history.pushState` fallback (`/login`, `/staff-login`, `/register`, `/session`) and `/api` + WebSocket upgrades (`Connection: upgrade`).
- **Why it matters**: Running uvicorn as `root` widens container breakout blast radius; missing healthcheck disables orchestrator restart/readiness detection; serving built React assets without SPA fallback breaks direct page loads/refreshes.
- **Evidence**: [Dockerfile:2-26](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L2-L26); [vite.config.js:10-20](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/vite.config.js#L10-L20); absence of frontend container/proxy config.
- **Recommended correction**: Create dedicated non-root user (e.g., `sern`), ensure upload directory permissions match, add `HEALTHCHECK` against `/api/health`, and add a production frontend container / Nginx configuration (`try_files $uri /index.html` + WebSocket reverse proxy) or explicit static CDN + API gateway specification.
- **Required before production**: **Yes**.

### `DCK-04` — Unpinned Dependencies & Python Version Skew (`3.11-slim` vs Host `3.13.0`)
- **Severity**: **MEDIUM**
- **What is wrong**: [backend/requirements.txt](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/requirements.txt) only pins `scikit-learn==1.6.1` (`L13`) while leaving `numpy>=1.26.0`, `pandas>=2.2.0`, `joblib>=1.3.0`, `fastapi>=0.110.0`, `sqlalchemy>=2.0.0`, `argon2-cffi>=23.1.0`, etc. open-ended. Meanwhile [AccidentDetectionML/requirements.txt:1-4](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/requirements.txt#L1-L4) pins `numpy==2.4.6`, `pandas==2.2.3`, `scikit-learn==1.6.1`, `joblib==1.6.0`, and [Dockerfile:2](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L2) specifies `FROM python:3.11-slim` while local tests ran on Python `3.13.0`.
- **Why it matters**: Open `>=` bounds can pull future breaking releases (or numpy/pickle incompatibilities with `accident_detection_final.pkl` / `2.x` -> `3.x`), and `python:3.11-slim` vs `numpy==2.4.6` compatibility must be built & tested cleanly (not assumed).
- **Evidence**: [backend/Dockerfile:2,15-16](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L2-L16); [backend/requirements.txt](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/requirements.txt); [AccidentDetectionML/requirements.txt](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/requirements.txt).
- **Recommended correction**: Align ML versions (`numpy==2.4.6`, `pandas==2.2.3`, `scikit-learn==1.6.1`, `joblib==1.6.0` or verified compatible upper bounds) and pin tested minor/patch locks across `backend/requirements.txt`; standardize container Python base (`3.11` or `3.13` tested in real Docker build).
- **Required before production**: **Yes**.

### `DCK-05` — Single-Worker `uvicorn` `CMD` Without `--proxy-headers` & Ephemeral Workdir Storage
- **Severity**: **LOW**
- **What is wrong**: [Dockerfile:26](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L26) runs `CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]` (handles `SIGTERM` properly in exec form, single worker process, no `--proxy-headers`). Note: running multiple workers (`--workers > 1`) requires enabling Redis (`RATE_LIMIT_BACKEND="redis"` + `RATE_LIMIT_REDIS_URL`) for [WSTicketService](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ws_ticket_service.py#L46-L56) and externalizing in-memory `TrafficService` state or keeping sticky WS sessions.
- **Evidence**: [Dockerfile:22-26](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/Dockerfile#L22-L26); [ws_ticket_service.py:46-93](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ws_ticket_service.py#L46-L93).
- **Recommended correction**: Document single-worker vs Redis-backed multi-worker topology clearly; add `--proxy-headers` when behind a trusted ingress reverse proxy.
- **Required before production**: **Recommended**.

---

## 5. Database & Persistence Architecture Review

Inspected [connection.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/database/connection.py), [base.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/database/base.py), [seed.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/database/seed.py), [alembic.ini](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic.ini), [alembic/env.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/env.py), migrations `0001`–`0006`, all `backend/app/models/*.py`, [spatial_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/spatial_service.py), [rate_limiter.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/rate_limiter.py), and [upload_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/upload_service.py).

**Static PostgreSQL Compatibility Assessment**: Core SQLAlchemy models (`Integer`, `String`, `Float`, `Boolean`, `DateTime`, `JSON`, `Text`), `rate_limiter.py`'s `ON CONFLICT (bucket_key, window_start) DO UPDATE ... RETURNING hit_count` with typed `DateTime()` bind parameters, and `AssignmentService`'s atomic conditional `UPDATE` are largely portable — **but actual PostgreSQL execution has NOT been tested yet**, and static review uncovered four concrete PostgreSQL/container persistence issues:

### `DB-01` — PostgreSQL Transaction Abort (`InFailedSqlTransaction`) in `SpatialService` Without PostGIS
- **Severity**: **HIGH**
- **What is wrong**: [spatial_service.py:42-71](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/spatial_service.py#L42-L71) and `L108-135` execute raw PostGIS `ST_Distance(ST_SetSRID(ST_MakePoint(...), 4326)::geography, ...)` whenever `not settings.DATABASE_URL.startswith("sqlite")`. If PostgreSQL lacks the PostGIS extension (or raises a SQL error), the `except Exception:` blocks catch the error **without rolling back or isolating the failed statement in a savepoint (`db.begin_nested()`)** before falling through to ORM Haversine queries (`L74`, `L137`).
- **Why it matters**: Unlike SQLite, PostgreSQL + `psycopg2` marks the entire active transaction aborted (`InFailedSqlTransaction`) on any failed SQL statement; catching the exception in Python causes all subsequent ORM queries in that request session to crash with HTTP `500`.
- **Evidence**: [spatial_service.py:21-29, 42-85, 108-146](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/spatial_service.py#L21-L146).
- **Recommended correction**: Guard PostGIS queries with `is_postgis_available` cached check and/or execute inside `with db.begin_nested():` savepoints (or `db.rollback()` cleanly on fallback) and handle PostgreSQL boolean/PostGIS absence cleanly.
- **Required before production**: **Yes** (unless guaranteed PostGIS extension + successful live verification).

### `DB-02` — Multi-Worker Startup `Base.metadata.create_all` & `seed_database_if_empty` Races
- **Severity**: **HIGH**
- **What is wrong**: [main.py:48-57](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L48-L57) unconditionally executes `Base.metadata.create_all(bind=engine)` and `seed_database_if_empty(db_session)` on every worker boot inside FastAPI `lifespan`.
- **Why it matters**: Running `create_all()` directly in production bypasses Alembic migration history (`alembic_version`), and multi-worker deployments race during simultaneous table creation or initial ambulance/hospital seeding (`seed.py:100-116` uses check-then-insert without locking/upsert).
- **Evidence**: [main.py:45-58](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/main.py#L45-L58); [seed.py:100-119](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/database/seed.py#L100-L119).
- **Recommended correction**: Run `alembic upgrade head` (and idempotent seeding CLI/init step) as an explicit pre-start release command, disabling `create_all()` when `APP_ENV == "production"`.
- **Required before production**: **Yes**.

### `DB-03` — Ephemeral Local Disk Storage for Uploaded Evidence Images
- **Severity**: **MEDIUM**
- **What is wrong**: [upload_service.py:39-44, 130-149](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/upload_service.py#L39-L149) writes validated citizen incident images to local disk (`UPLOAD_DIR="uploads"` -> `/app/backend/uploads/incidents/{incident_id}/{uuid}.{ext}`).
- **Why it matters**: Inside containers, container restarts/redeploys wipe local filesystem uploads, and horizontally scaled API containers will return `404` (`Stored media file is missing` at [incidents.py:255](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/incidents.py#L255)) when another replica serves the download request.
- **Evidence**: [upload_service.py:39-44, 130-159](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/upload_service.py#L39-L159); [config.py:64](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L64).
- **Recommended correction**: Mount a persistent shared RWX volume at `UPLOAD_DIR` for single-node/shared-FS deployments, or migrate evidence storage to S3-compatible object storage (`boto3`) prior to multi-node scaling.
- **Required before production**: **Yes** (persistent volume minimum; object storage for multi-node).

### `DB-04` — Alembic `0002` PostgreSQL `JSON` Backfill Mismatch & Minor ORM-vs-Migration Drift
- **Severity**: **MEDIUM**
- **What is wrong**:
  1. [0002_phase2_core_schema.py:218-221](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0002_phase2_core_schema.py#L218-L221) executes `sa.text("UPDATE hospitals SET hospital_code = :code, facilities = :fac WHERE id = :hid")` passing string `'["EMERGENCY", "TRAUMA", "ICU"]'` directly against `JSON` column `facilities` (raises `DatatypeMismatch` in PostgreSQL `psycopg2` if upgrading a non-empty `hospitals` table; empty fresh PG runs skip the loop).
  2. Foreign keys declared in ORM (`users.ambulance_id`, `users.hospital_id` at [user.py:17-18](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/user.py#L17-L18); `ambulances.assigned_staff_user_id` at [ambulance.py:24](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/ambulance.py#L24); `hospitals.registered_by_user_id` at [hospital.py:33](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/hospital.py#L33); `emergencies.hospital_responded_by_user_id` / `handover_confirmed_by_user_id` at [emergency.py:24,30](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/emergency.py#L24-L30)) are omitted in migrations `0002` and `0005`.
- **Why it matters**: Upgrading a seeded/populated PostgreSQL schema across `0001 -> 0002` fails on `facilities`; omitted FKs allow minor autogenerate drift and lack DB-level referential checks for those user ID columns.
- **Evidence**: [0002_phase2_core_schema.py:44-103, 209-229](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0002_phase2_core_schema.py#L44-L229); [0005_m4_hospital_handover_fields.py:35-40](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0005_m4_hospital_handover_fields.py#L35-L40).
- **Recommended correction**: Use `bindparam("fac", type_=sa.JSON())` (or `CAST(:fac AS JSON)`) in `0002` and validate full `alembic upgrade head` against a real PostgreSQL container; reconcile missing FK constraints in a follow-up migration if needed.
- **Required before production**: **Recommended / Yes if upgrading non-empty PG**.

### `DB-05` — `AuditLog` Immutability Enforced at ORM Instance Level Only
- **Severity**: **MEDIUM**
- **What is wrong**: [audit_log.py:23-30](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/audit_log.py#L23-L30) uses SQLAlchemy `before_update` and `before_delete` instance events. No PostgreSQL `BEFORE UPDATE`/`BEFORE DELETE` triggers or DB-role `REVOKE UPDATE, DELETE` restrictions exist.
- **Why it matters**: Bulk SQL/ORM queries or compromised app DB credentials could modify or delete `audit_logs` directly at the database layer.
- **Evidence**: [audit_log.py:23-30](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/audit_log.py#L23-L30).
- **Recommended correction**: Add PostgreSQL database-level append-only triggers (and least-privilege DB role separating `app_user` from migration role) during production DB setup.
- **Required before production**: **Recommended (P1 hardening from M5 S-08)**.

### `DB-06` — SQLite Concurrency Constraints & Stale MySQL Documentation
- **Severity**: **MEDIUM**
- **What is wrong**: Default SQLite (`backend/sern.db`) uses file-level locks unsuitable for multi-worker/high-concurrency production (`connection.py:7-25`, `rate_limiter.py:88-107`). Meanwhile [backend/.env.example:20-21](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/.env.example#L20-L21) and [backend/README.md:64,75-79](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/README.md#L64-L79) still tell deployers to configure `# DATABASE_URL=mysql+pymysql://...` even though `pymysql` is absent from `requirements.txt` and `SpatialService`/`rate_limiter.py` target PostgreSQL (`postgresql+psycopg2://`).
- **Evidence**: [connection.py:6-27](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/database/connection.py#L6-L27); [backend/.env.example:20-21](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/.env.example#L20-L21); [backend/README.md:64,75-79](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/README.md#L64-L79).
- **Recommended correction**: Enforce PostgreSQL (`postgresql+psycopg2://`) in production and update `.env.example` and `README.md` cleanly.
- **Required before production**: **Yes (`.env.example` cleanup + PostgreSQL deployment)**.

---

## 6. ML Runtime & Deployment Compatibility Findings

Inspected [ml_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ml_service.py), [predictor.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/predictor.py), [feature_extraction.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/feature_extraction.py), [accident_detection_final.pkl](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/models/accident_detection_final.pkl) (presence/layout only — not loaded or modified), and [ml_advisory.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ml_advisory.py).

- **Verified ML Safeguards**:
  - **29-Feature Contract Preserved**: `FEATURE_COLUMNS` in [feature_extraction.py:6-36](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/feature_extraction.py#L6-L36) enforces exact ordering (`vehiclesize`, `gyro_is_hd`, `acc_*`, `gyro_*`, `speed_*`) checked against `self.feature_columns` at [predictor.py:20-21](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/predictor.py#L20-L21).
  - **Advisory-Only & Graceful Failure**: [ml_service.py:37-45, 66-92](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ml_service.py#L37-L92) isolates load/runtime exceptions into `self._load_error` and `MLServiceError`. A missing or corrupt model sets `ml_model_loaded: False` in `/api/health` without crashing unrelated routes (`incidents`, `fleet`, `hospitals`, `dispatch`, `handover`, `analytics`, `reports`) and **never** auto-verifies incidents or triggers dispatch.
- **Runtime / Container Findings**:
  - **Container Omission (`DCK-02` — CRITICAL)**: `Dockerfile:19` omits `AccidentDetectionML/ml_module`, breaking `from ml_module.predictor import AccidentPredictor` inside containers.
  - **`ML_MODEL_PATH` Ignored by `AccidentPredictor` (`LOW`)**: [predictor.py:7-8, 14](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/AccidentDetectionML/ml_module/predictor.py#L7-L14) loads `BASE_DIR / "models" / "accident_detection_final.pkl"`, and `ml_service.py:40` constructs `AccidentPredictor()` without reading `settings.ML_MODEL_PATH` ([config.py:51-53](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py#L51-L53)). Works if standard repo/container folder layout (`/app/AccidentDetectionML/models/...`) is maintained, but overrides via `ML_MODEL_PATH` env var do not redirect model loading.
  - **Dependency Version Alignment (`DCK-04` — MEDIUM)**: `joblib.load` (`predictor.py:14`) on pickled `RandomForestClassifier` (`accident_detection_final.pkl`) is sensitive to `scikit-learn==1.6.1`, `numpy`, `pandas`, and `joblib` mismatches between build and runtime. Must align container pins strictly with `AccidentDetectionML/requirements.txt`.

---

## 7. Deployment Architecture Review

1. **Frontend Hosting (`frontend/`)**:
   - Compiled Vite bundle (`dist/`) is a pure client-side React SPA using `window.history.pushState` routes (`/`, `/login`, `/staff-login`, `/register`, `/session`). Production hosting (Nginx/Caddy/CDN) must serve static assets with SPA rewrite fallback (`index.html`) — currently **no Nginx config or frontend Dockerfile exists**.
   - [env.js:6](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/config/env.js#L6) reads `import.meta.env.VITE_API_BASE_URL` **at Vite build time** (default `/api`). If frontend & backend are hosted on separate domains, `VITE_API_BASE_URL` must be baked cleanly to `https://<api-host>/api`, requiring matching backend `CORS_ORIGINS` and `wss://` TLS WebSocket upgrades. Notice [frontend/src/hooks/useOperationsSocket.js:6-13](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/hooks/useOperationsSocket.js#L6-L13) derives `ws://`/`wss://` automatically from `API_BASE_URL` or `window.location.protocol`.
2. **Backend Hosting & Multi-Worker Coordination**:
   - Reverse proxy (Nginx / ALB / Render / Cloud Run) must terminate TLS (`https://` & `wss://`), forward WebSocket upgrade headers (`Upgrade`, `Connection`), and set reasonable upload body caps (`>= 30 MB` for up to 5 x 5 MB multipart images + form data).
   - **Multi-Worker State Constraint**: Rate limiting (`rate_limiter.py`) already shares state via PostgreSQL (`rate_limit_entries`) or Redis (`RATE_LIMIT_REDIS_URL`). However, `WSTicketService` (`ws_ticket_service.py`) and `ws_manager.active_connections` (`websocket_manager.py`) + `TrafficService._active_corridors` are process-local unless Redis is configured (`RATE_LIMIT_BACKEND="redis"` + `RATE_LIMIT_REDIS_URL`) and WebSocket ingress uses sticky sessions or Redis pub/sub.
3. **Database, Backups & Rollback**:
   - Production requires managed **PostgreSQL 15+** (+ PostGIS if DB spatial queries desired, after fixing `DB-01`) with automated daily snapshots + PITR WAL archiving.
   - Rollback requires pre-migration database snapshot + verified reversible Alembic downgrades (`alembic downgrade <prev_rev>`) before rolling back container image tags.
4. **Storage & Monitoring**:
   - Mount durable volume at `/app/backend/uploads` (or object storage) and add periodic disk/orphaned-media monitoring alongside `/api/health` readiness probes (status `healthy`, `database: connected`, `ml_model_loaded: true`) and structured JSON log forwarding without exposing `JWT_SECRET` or WS tickets.

---

## 8. Regression & Security Preservation Verification (M1–M6.1)

Verified statically across codebase (zero functional/security weakenings found):

| Security / Integrity Guarantee | Status | Verified Code Location(s) |
|---|---|---|
| **Argon2id + Legacy SHA-256 Login Upgrade** | **VERIFIED** | [passwords.py:10-70](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/utils/passwords.py#L10-L70); [auth.py:137-155, 615-638](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py#L137-L638) |
| **Fail-Closed RBAC & Anti-Enumeration** | **VERIFIED** | [auth.py:360-420, 606-620](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py#L360-L620) (`401 "Invalid email or password."` + constant-work dummy Argon2 verify) |
| **Citizen, Ambulance & Hospital Resource Isolation** | **VERIFIED** | `incidents.py`, [ambulances.py:24-119](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ambulances.py#L24-L119), [hospitals.py:18-105](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospitals.py#L18-L105), [emergencies.py:23-105](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/emergencies.py#L23-L105), `fleet_service.py`, `hospital_service.py`, `handover_service.py` |
| **Multi-Worker DB Rate Limiting (`429`)** | **VERIFIED** | [rate_limiter.py:70-260](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/rate_limiter.py#L70-L260); [0006_m6_rate_limit_table.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0006_m6_rate_limit_table.py) |
| **Single-Use WebSocket Tickets & Retired `?token=`** | **VERIFIED** | [ws_ticket_service.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/ws_ticket_service.py); [ws.py:72-180](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/ws.py#L72-L180); [useOperationsSocket.js](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/hooks/useOperationsSocket.js) |
| **Per-Connection WS Filtering & PII Redaction** | **VERIFIED** | [websocket_manager.py:34-439](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/websocket_manager.py#L34-L439) |
| **No Auto-Verify/Dispatch & Explicit Handover Gate** | **VERIFIED** | [accident_service.py:150-200](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/accident_service.py#L150-L200); [dispatch_v1.py:83-255](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/dispatch_v1.py#L83-L255); [emergencies.py:160-175](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/emergencies.py#L160-L175); `handover_service.py` |
| **Non-Mutating Dispatch Simulator (`simulate`)** | **VERIFIED** | [dispatch_v1.py:42-80](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/dispatch_v1.py#L42-L80) |
| **Audit Logging & Admin-Only Exports** | **VERIFIED** | [audit_log.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/audit_log.py), [audits.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/audits.py), [reports_v1.py](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/reports_v1.py) |

*Informational Preservation Observation*: In [auth.py:372-383](file:///c:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/auth.py#L372-L383), deactivated DB users (`is_active=False`) fail closed cleanly (`401`), while hard-deleted DB user rows (`db_user is None`) still rely on JWT signature/expiry (kept intentionally for M1–M4 synthetic test compatibility; soft-deactivation should be enforced operationally).

---

## 9. Verification Status Matrix (Explicit Classification)

| Check Area | Classification | Details |
|---|---|---|
| Git/Repository Isolation & Safety | **VERIFIED** | Verified clean workspace boundaries and untouched `SERN` / ML model / DB. |
| Config, CORS, JWT, Health & Error Inspection | **VERIFIED** | All issues mapped cleanly with exact lines (`CFG-01`–`CFG-07`). |
| Docker & Dependency Static Audit | **VERIFIED / FAILED (Readiness)** | `Dockerfile`, `requirements.txt`, and missing `.dockerignore` fail production readiness (`DCK-01`–`DCK-05`). |
| SQLite Migrations `0001`–`0006` & Data Integrity | **VERIFIED** | Confirmed prior M6.1 check (`integrity: ok`, `0006` head, round-trip tests in M6.1). |
| PostgreSQL Compatibility Analysis | **VERIFIED WITH LIMITATIONS** | Static ORM/SQL/Alembic audit identified `DB-01` (`SpatialService` tx abort) & `DB-04` (`0002` JSON cast); live PG execution unrun. |
| M1–M6.1 Security Control Preservation | **VERIFIED** | Verified across code; M6.1 `124` pytest + Vite build passed prior to read-only M7.1 with zero intervening edits. |
| Live Docker Build (`python:3.11-slim`), Live PostgreSQL + PostGIS, Redis Cluster, Nginx/TLS/Ingress, Live SMS/SMTP/FCM | **NOT VERIFIED** | Requires M7.1 implementation + container/DB/infra runtime environment (disallowed in read-only M7.1). |

---

## 10. Prioritized Remediation Plan for M7.1 Implementation

| Priority | Finding IDs | Target Action | Target File(s) |
|---|---|---|---|
| **P0 (Mandatory Pre-Deploy)** | `DCK-01`, `DCK-02`, `DCK-03` | Create root `.dockerignore`; add `COPY AccidentDetectionML/ml_module` in `Dockerfile`; run container as non-root `USER`; add `HEALTHCHECK`; add production frontend `Dockerfile` / Nginx SPA + WebSocket proxy template | `.dockerignore`, `backend/Dockerfile`, `frontend/Dockerfile` / `nginx.conf` |
| **P0 (Mandatory Pre-Deploy)** | `CFG-01`, `CFG-02`, `CFG-03`, `CFG-04` | Enforce production `Settings` `@model_validator` (`DEBUG=False`, min-32-char `JWT_SECRET`, non-wildcard HTTPS `CORS_ORIGINS`, `DEMO_STAFF_LOGIN_ENABLED=False`, non-SQLite `DATABASE_URL`); fix `is_wildcard = any(o == "*" for o in origins)`; sanitize `/api/health` errors & disable `/docs` in production | `backend/app/config.py`, `backend/app/main.py`, `backend/app/routes/auth.py`, `backend/app/routes/health.py`, `backend/.env.example` |
| **P0 (Mandatory Pre-Deploy)** | `DB-01`, `DB-02`, `DB-04` | Wrap PostGIS calls in `with db.begin_nested():` + safe availability check; skip `create_all()`/`seed` in `APP_ENV=production` in favor of explicit Alembic CLI pre-start command; fix `0002` `JSON` bind (`bindparam(..., type_=sa.JSON())`) | `backend/app/services/spatial_service.py`, `backend/app/main.py`, `backend/alembic/versions/0002_phase2_core_schema.py` |
| **P1 (Operational Production Hardening)** | `CFG-05`, `DCK-04`, `DCK-05`, `DB-03`, `DB-06` | URL-encode `POSTGRES_USER`/`POSTGRES_PASSWORD` with `quote_plus`; pin compatible `backend/requirements.txt` deps (`numpy`, `pandas`, `joblib`); configure persistent storage volume for `UPLOAD_DIR`; add `docker-compose.yml` (Backend + PostgreSQL + Redis + Nginx/Frontend) for reproducible verification; remove stale MySQL `.env.example` / `README.md` text | `backend/app/config.py`, `backend/requirements.txt`, `backend/.env.example`, `backend/README.md`, `docker-compose.yml` |
| **P2 (Defense-in-Depth)** | `DB-05`, `CFG-06`, ML path | Add PostgreSQL `audit_logs` immutability triggers (`BEFORE UPDATE`/`DELETE`) migration, trusted-proxy IP check for `X-Forwarded-For`, and optional `AccidentPredictor(model_path=settings.ML_MODEL_PATH)` wiring without altering model weights | `backend/alembic/versions/*`, `backend/app/services/rate_limiter.py`, `backend/app/services/ml_service.py` |

---

## 11. Checks Deferred Pending Container / Infrastructure Runtime

The following cannot be verified statically and should be executed cleanly once M7.1 fixes are authorized and applied:
1. Real `docker build` (verifying `python:3.11-slim` / `numpy==2.4.6` / `scikit-learn==1.6.1` wheel compatibility and zero `.env`/`sern.db` leakage via `docker history`/image inspection).
2. Container smoke test verifying `/api/health` (`ml_model_loaded: true`), `MLService.predict`, and `UploadService` against mounted persistent volumes.
3. Live PostgreSQL (with and without PostGIS) `alembic upgrade head` -> `downgrade base` -> `upgrade head` and multi-worker `uvicorn` concurrent assignment + `rate_limit_entries` verification.
4. Multi-worker `RATE_LIMIT_BACKEND="redis"` verification for `WSTicketService` and `RateLimiterService`.
5. Production Nginx/TLS reverse-proxy verification (`https://` + `wss://` WebSocket ticket flow + SPA history routing refresh).
