# SERN2 — M10 Staging Environment & Deployment Verification Report

**Project:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Final Verdict:** **NOT READY**  
*(Reproducible staging Compose/env manifests, Playwright browser E2E suite, and GitHub Actions CI pipeline are implemented and all host-runnable checks passed (`146` pytest, `eslint`, `vite build`, Alembic `0009`, SQLite `ok`, E2E syntax), but live container build/startup, PostgreSQL 16 execution, and Playwright browser execution could not run on this Windows host because Docker, PostgreSQL, and Playwright are unavailable.)*

---

## 1. Phase 1 — Infrastructure Audit & Remediation

Audited `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `.dockerignore`, `.env.example`, Alembic migrations, and `health.py`:

- **Fixed `frontend` startup ordering (`docker-compose.yml`)**: Changed `depends_on: - backend` to `depends_on: backend: condition: service_healthy` so Nginx waits for `/api/health` (`alembic upgrade head && uvicorn`) before serving traffic.
- **Fixed `POSTGRES_PASSWORD` URL-escaping (`docker-compose.yml`)**: Switched from raw string interpolation in `DATABASE_URL` to passing `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST=postgres`, `POSTGRES_PORT=5432`, `POSTGRES_DB` so `Settings.assemble_db_url` percent-encodes credentials safely.
- **Added isolated staging stack**:
  - `docker-compose.staging.yml` (`name: sern2-staging`, isolated `sern_staging_pgdata` & `sern_staging_uploads` volumes).
  - `.env.staging.example` (staging-only template; zero secrets copied from `backend/.env`).
  - Updated `.dockerignore` to exclude `e2e/` and `.github/` from container build contexts.

---

## 2. Phase 3 & Phase 5 — Browser E2E Suite & CI Pipeline

- **Playwright Browser E2E Suite (`e2e/`)**:
  - `e2e/package.json`, `e2e/playwright.config.js`, `e2e/tests/staging-e2e.spec.js`.
  - Covers `/api/health` (`ml_model_loaded: true`), Nginx SPA fallback (`/`, `/login`, `/staff-login`, `/register` + reload), Nginx `/api/ws` WebSocket upgrade with single-use ticket, Citizen registration/login, Admin login, Ambulance Staff provisioning & login, password reset + session revocation, Hospital Staff invitation, and unauthorized access checks.
- **GitHub Actions CI Pipeline (`.github/workflows/ci-staging.yml`)**:
  - Job `backend-and-postgres`: starts `postgres:16-alpine`, runs `alembic upgrade head`, runs `pytest -q`.
  - Job `frontend-lint-build`: runs `npm ci`, `npm run lint`, `npm run build`.
  - Job `staging-docker-and-e2e`: builds & boots `docker-compose.yml` + `docker-compose.staging.yml`, verifies `/api/health`, bootstraps one-time staging admin (`python -m app.cli.bootstrap_admin`), installs Chromium & runs Playwright E2E, uploads `playwright-report/` + `staging-compose.log` artifacts, and tears down volumes (`down -v`).

---

## 3. Phase 6 — Execution & Evidence Classification

### Locally Executed and Passed
- `cd backend; python -m pytest -q`: **`146 passed, 1 warning in 116.06s`**
- `cd frontend; npm run lint`: **`eslint .` exited `0`**
- `cd frontend; npm run build`: **`vite build` succeeded (`2350` modules, `37.48s`)**
- `cd backend; python -m alembic current`: **`0009_m7_user_token_version (head)`**
- SQLite `PRAGMA integrity_check`: **`ok`** (`hospitals: 7`, `users: 12` preserved untouched)
- `node --check ../e2e/playwright.config.js` & `node --check ../e2e/tests/staging-e2e.spec.js`: **exited `0`**

### Container Executed and Passed
- **None** (Docker Engine / Docker Compose not installed on host).

### CI Configured but Not Executed
- `.github/workflows/ci-staging.yml` created and validated statically; not pushed or triggered per constraints.

### Environment Unavailable
- **Docker / Docker Compose**: Not installed on host (`docker`, `docker-compose` unavailable).
- **PostgreSQL 16**: Not installed on host (`psql`, `pg_ctl`, `psycopg2` unavailable).
- **Playwright / Chromium**: Not installed on host (`playwright` unavailable; did not install without approval).

### Failed
- **None**.

---

## 4. Remaining Blockers for `READY` Verdict

1. Execute `docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml up -d --build` on a Docker-enabled host or via GitHub Actions `ci-staging.yml`.
2. Verify live PostgreSQL 16 migrations, container healthchecks, restart persistence (`docker compose restart`), Nginx SPA fallback, WebSocket `/api/ws` upgrade, and full Playwright E2E pass (`npx playwright test`).
