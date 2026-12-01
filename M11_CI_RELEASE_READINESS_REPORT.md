# SERN2 — M11 CI Pipeline Preflight & Release Readiness Report

**Project:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Final Verdict:** **READY FOR CONTROLLED STAGING EXECUTION**  
*(All preflight audits, YAML schema validation, Playwright selector/flow fixes, Docker/PostgreSQL/Nginx configuration checks, security checks, `146` backend tests, `eslint`, `vite build`, Alembic `0009`, and SQLite integrity checks passed. Remote GitHub Actions / Docker / PostgreSQL / Playwright runtime execution has **not** yet been triggered and will be verified on the first controlled staging run.)*

---

## 1. Issues Found & Fixes Implemented

| Area | Issue Found | Fix Implemented |
|---|---|---|
| **CI E2E Install (`.github/workflows/ci-staging.yml`)** | `npm ci` in `e2e/` would fail on CI because `e2e/package-lock.json` is not committed. | Changed `npm ci` to `npm install` in `staging-docker-and-e2e`. |
| **Playwright Token Key (`e2e/tests/staging-e2e.spec.js`)** | Checked `localStorage.getItem('sern_token')`, whereas `frontend/src/config/env.js` stores JWTs under `sern_access_token`. | Updated to `localStorage.getItem('sern_access_token')`. |
| **Playwright Registration Form (`e2e/tests/staging-e2e.spec.js`)** | `CitizenRegistration.jsx` requires `name`, `email`, `password`, and `confirmPassword`; generic `input[type="password"]` would fail strict-mode matching. | Updated to exact selectors `input[name="name"]`, `input[name="email"]`, `input[name="password"]`, `input[name="confirmPassword"]`. |
| **Playwright Staff Login & Role Selector (`e2e/tests/staging-e2e.spec.js`)** | `StaffRoleSelector.jsx` is a custom ARIA `listbox` (`.role-selector__trigger` + `role="option"`), and `StaffLogin.jsx` uses `staffEmail`, `staffPassword`, `credentialId`. | Added `selectStaffRole(page, roleLabel)` helper and updated to exact `input[name="staffEmail"]`, `input[name="staffPassword"]`, `input[name="credentialId"]`. |
| **Playwright Browser Session Revocation & Cross-Unit Check** | Session revocation was only checked via API login, not active browser session reload, and cross-ambulance API isolation was missing. | Added `ambPage.reload()` assertion confirming revoked JWT clears session back to `/login` / `/staff-login`, plus cross-ambulance `403` verification. |

---

## 2. Workflow, Playwright, Docker & Security Audit Summary

- **GitHub Actions (`.github/workflows/ci-staging.yml`)**:
  - Validated with `yaml.safe_load`: 3 jobs (`backend-and-postgres`, `frontend-lint-build`, `staging-docker-and-e2e`).
  - Triggers: `pull_request` (`main`) and `workflow_dispatch` (manual controlled run; no auto-deploy).
  - PostgreSQL 16 service healthcheck (`pg_isready`), `alembic upgrade head`, `pytest -q`, `npm ci && npm run lint && npm run build`, `docker compose` staging build/up, `/api/health` (`ml_model_loaded: true`), one-time `bootstrap_admin`, Playwright Chromium E2E, `if: always()` artifact upload (`playwright-report/`, `test-results/`, `staging-compose.log`), and `docker compose down -v` cleanup.
- **Docker & PostgreSQL Configuration**:
  - `backend/Dockerfile`: copies `AccidentDetectionML/ml_module` & `models`, runs as non-root `USER sern`, includes `HEALTHCHECK`, passes `--proxy-headers`.
  - `frontend/Dockerfile` + `frontend/nginx.conf`: builds Vite with `VITE_API_BASE_URL=/api`, serves SPA fallback (`try_files $uri $uri/ /index.html;`), proxies `/api/` (`client_max_body_size 30m;`), and upgrades `/api/ws` WebSockets.
  - `docker-compose.yml` + `docker-compose.staging.yml` + `.env.staging.example`: `APP_ENV=production`, `DEBUG=False`, `DEMO_STAFF_LOGIN_ENABLED=False`, `JWT_REQUIRE_CONFIGURED=True`, `frontend` waits on `backend: condition: service_healthy`, isolated `sern_staging_pgdata` & `sern_staging_uploads` volumes.
- **Security Review**:
  - `.dockerignore` excludes `.env`, `backend/.env`, `*.db`, `backend/backups/`, `backend/uploads/`, `backend/tests/`, `e2e/`, `.github/`.
  - No real secrets in tracked files; no default production accounts; `DEMO_STAFF_LOGIN_ENABLED` disabled in staging/production; E2E uses ephemeral run-scoped test accounts (`runId`) against `sern_staging`, never `sern.db`.

---

## 3. Checks Actually Executed vs. Still Unverified

### Executed and Passed Locally
- `yaml.safe_load('.github/workflows/ci-staging.yml')`: **YAML OK** (`['backend-and-postgres', 'frontend-lint-build', 'staging-docker-and-e2e']`).
- `node --check e2e/playwright.config.js` & `node --check e2e/tests/staging-e2e.spec.js`: **Exited 0**.
- `cd backend; python -m pytest -q`: **`146 passed, 1 warning in 113.49s`**.
- `cd frontend; npm run lint; npm run build`: **`eslint .` exited `0`; `vite build` transformed `2350` modules (`34.01s`)**.
- `cd backend; python -m alembic current`: **`0009_m7_user_token_version (head)`**.
- SQLite `PRAGMA integrity_check`: **`ok`** (`sern.db` preserved untouched).

### Unverified Until First Controlled Staging Execution
- Live GitHub Actions runner execution of `.github/workflows/ci-staging.yml`.
- Live PostgreSQL 16 `alembic upgrade head` & runtime queries.
- Live Docker Compose image build, `HEALTHCHECK`, Nginx SPA/WS proxy, and Playwright Chromium E2E run.

---

## 4. Exact Steps for the First Controlled Staging Run

1. **Review & Commit Locally (when authorized by user)**:
   - Review `git status` and `git diff` to confirm zero secrets or `.env` files are staged.
   - Commit and push to a feature/PR branch targeting `main` (or `main` with `workflow_dispatch`).
2. **Trigger Controlled CI Run**:
   - Open GitHub -> **Actions** -> **SERN2 Staging & Deployment Verification** -> **Run workflow** (`workflow_dispatch`), or open a Pull Request targeting `main`.
3. **Verify Run & Inspect Artifacts**:
   - Confirm `backend-and-postgres`, `frontend-lint-build`, and `staging-docker-and-e2e` all pass green.
   - Download `staging-e2e-artifacts` (`playwright-report/` and `staging-compose.log`) to review traces/logs.
4. **Local Docker Host Alternative (if running on a Docker-enabled workstation)**:
   ```bash
   cp .env.staging.example .env.staging   # populate strong staging-only values
   docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml up -d --build
   docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml exec -T -e BOOTSTRAP_ADMIN_PASSWORD="<12+-char-password>" backend python -m app.cli.bootstrap_admin --name "Staging Admin" --email admin@staging.sern.local --credential-id ADMIN-STG-01
   cd e2e && npm install && npx playwright install chromium && E2E_ADMIN_PASSWORD="<12+-char-password>" npx playwright test
   docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml down -v
   ```
