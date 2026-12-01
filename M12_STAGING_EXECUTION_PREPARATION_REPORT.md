# SERN2 — M12 Controlled Staging Execution Preparation Report

**Project:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Final Verdict:** **READY FOR AUTHORIZED STAGING RUN**  
*(All CI workflow triggers, staging isolation, execution sequence, E2E self-containment, and artifact sensitivity checks are verified. No commits, pushes, or workflow runs have been executed; waiting for explicit user authorization.)*

---

## 1. Workflow Trigger & Branch Requirements (`.github/workflows/ci-staging.yml`)

- **Triggers**:
  - `pull_request` targeting branch `main`
  - `workflow_dispatch` (manual trigger in GitHub Actions UI or `gh workflow run`)
- **Current local branch**: `main`.
- **Production isolation**: No `push` auto-deploy trigger, no SSH/cloud deploy steps, and no production credentials exist in the workflow.

---

## 2. Required Secrets & Environment Variable Names

- **GitHub Repository Secrets Required**: **None** for the ephemeral CI staging run (the workflow generates isolated, ephemeral CI-only values per run).
- **CI Environment Variables Used (names only)**:
  - `backend-and-postgres`: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `APP_ENV`, `DEBUG`, `JWT_REQUIRE_CONFIGURED`, `JWT_SECRET`, `DEMO_STAFF_LOGIN_ENABLED`, `RATE_LIMIT_ENABLED`, `CORS_ORIGINS`, `DATABASE_URL`
  - `staging-docker-and-e2e`: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `JWT_SECRET`, `FRONTEND_PORT`, `CORS_ORIGINS`, `BOOTSTRAP_ADMIN_PASSWORD`, `E2E_BASE_URL`, `E2E_ADMIN_EMAIL`, `E2E_ADMIN_PASSWORD`, `E2E_ADMIN_ID`
- **Local Staging Host Template**: `.env.staging.example` (copy to `.env.staging`, which is ignored by root `.gitignore`).

---

## 3. Staging Isolation Evidence

- **Compose Project & Volumes (`docker-compose.staging.yml`)**:
  - Project name: `sern2-staging`
  - Dedicated PostgreSQL 16 volume: `sern_staging_pgdata` (`/var/lib/postgresql/data`)
  - Dedicated uploads volume: `sern_staging_uploads` (`/app/backend/uploads`)
  - `postgres:16-alpine` service uses `POSTGRES_DB=sern_staging` inside the container network.
- **Local Data Protection**:
  - `.dockerignore` excludes `.env`, `backend/.env`, `*.db` (`backend/sern.db`), `backend/backups/`, `backend/uploads/`, `backend/tests/`, `e2e/`, and `.github/`.
  - Root `.gitignore` ignores `.env.staging`, `e2e/node_modules/`, `e2e/playwright-report/`, `e2e/test-results/`, and `staging-compose.log`.
  - `docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml down -v` is scoped exclusively to project `sern2-staging` and cannot remove local `backend/sern.db`, `backend/uploads/`, `backend/.env`, or unrelated volumes.

---

## 4. CI Execution Sequence & Failure Handling

1. **`backend-and-postgres`** (`ubuntu-latest` + `postgres:16-alpine` service with `pg_isready` healthcheck):
   - `pip install -r backend/requirements.txt` -> `alembic upgrade head && alembic current` -> `pytest -q` (`146` tests).
2. **`frontend-lint-build`** (`ubuntu-latest`, runs in parallel with job 1):
   - `npm ci` -> `npm run lint` -> `npm run build`.
3. **`staging-docker-and-e2e`** (`needs: [backend-and-postgres, frontend-lint-build]` — blocked if either fails):
   - Generates ephemeral `.env.staging` -> `docker compose ... up -d --build` (Compose `depends_on` waits for `postgres` healthy and `backend` `/api/health` healthy before `frontend` Nginx starts).
   - Polls `http://localhost:8080/api/health` for `ml_model_loaded:true` (fails job with `exit 1` if unhealthy after 90s, stopping E2E).
   - Runs one-time `python -m app.cli.bootstrap_admin` inside `backend` container.
   - Runs `npx playwright test` against `http://localhost:8080`.
   - `if: always()` captures `staging-compose.log`, uploads `staging-e2e-artifacts`, and runs `docker compose ... down -v`.
- **Artifact Sensitivity**: Updated `e2e/playwright.config.js` to set `trace: 'off'` and `video: 'off'` (keeping `screenshot: 'only-on-failure'`) so Playwright HAR traces never store raw JWTs or login passwords in CI artifacts.

---

## 5. E2E Readiness & External Dependencies

- **Self-Contained**: `e2e/tests/staging-e2e.spec.js` creates run-scoped accounts (`e2e.citizen.<ts>@sern.test`, `e2e.medic.<ts>@sern.test`, `e2e.hosp.<ts>@sern.test`) inside `sern_staging`, exercises Nginx SPA fallback, `/api/health`, `/api/ws` WebSocket upgrade, Citizen registration, Admin/Ambulance login, RBAC (`403`), cross-ambulance isolation (`403`), password reset + browser reload session revocation, and Hospital invitation.
- **No Real External Services**: All notifications run in simulated mode (`is_simulated=True`), no external SMS/SMTP/FCM keys are set, and no real dispatches or local `sern.db` records are touched.
- **External Dependencies Required at Runtime**: Docker Engine + Compose v2, PostgreSQL 16 (`postgres:16-alpine`), and Playwright Chromium (`npx playwright install --with-deps chromium`) — all provided on GitHub `ubuntu-latest` runners, unavailable on this Windows host.

---

## 6. Remaining Blockers

- **Host environment**: Docker, PostgreSQL, and Playwright are not installed on this Windows machine, so live execution requires either a Docker-enabled workstation or an authorized GitHub Actions run.
- **Authorization gate**: Repository changes are uncommitted/unpushed per instructions until the user explicitly authorizes committing, pushing, and triggering the workflow.

---

## 7. Exact Safe Commands for the Eventual First Staging Run

**Option A — GitHub Actions (Recommended, after explicit authorization to commit & push):**
```bash
git status
# Stage, commit, and push to a PR branch targeting main (or main), then trigger manually:
gh workflow run ci-staging.yml
```

**Option B — Local Docker-Enabled Workstation:**
```bash
cp .env.staging.example .env.staging
# Edit .env.staging with strong staging-only POSTGRES_PASSWORD and >=32-char JWT_SECRET
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml up -d --build
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml exec -T -e BOOTSTRAP_ADMIN_PASSWORD="<12+-char-password>" backend python -m app.cli.bootstrap_admin --name "Staging Admin" --email admin@staging.sern.local --credential-id ADMIN-STG-01
cd e2e && npm install && npx playwright install chromium && E2E_ADMIN_PASSWORD="<12+-char-password>" npx playwright test
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml down -v
```
