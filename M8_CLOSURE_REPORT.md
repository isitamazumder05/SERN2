# SERN2 — M8 Closure Report: Deployment Runtime Verification

**Project:** SERN2 (`C:\Users\ISITA\OneDrive\Desktop\SERN2`)  
**Final Verdict:** **NOT READY** (for live containerized production deployment until Docker, PostgreSQL, and Nginx/WS runtime checks are executed on a host with Docker & PostgreSQL).

---

## 1. Environment Discovery (Part A)

Checked executables on `PATH`, standard Windows installation directories, WSL, and Python packages (zero system tools installed or modified):

| Tool / Runtime | Check Result | Status |
|---|---|---|
| `docker`, `docker-compose` | Not on `PATH`; `C:\Program Files\Docker` = `False` | **UNAVAILABLE** |
| `podman` | Not on `PATH`; `C:\Program Files\Podman` = `False` | **UNAVAILABLE** |
| `psql`, `pg_ctl`, `initdb` | Not on `PATH`; `C:\Program Files\PostgreSQL` = `False` | **UNAVAILABLE** |
| `wsl` | `C:\Windows\system32\wsl.exe` present; `wsl -l -q` returned `Wsl/E_ACCESSDENIED` | **UNAVAILABLE** |
| `psycopg2`, `playwright`, `selenium` (Python) | `importlib.util.find_spec(...)` = `False` for all three (`sqlite3` = `True`) | **UNAVAILABLE** |
| `Google Chrome` / `Microsoft Edge` | `C:\Program Files\Google\Chrome` = `True`; `C:\Program Files (x86)\Microsoft\Edge` = `True` | **INSTALLED (Binary Only)** |

---

## 2. Verification Classification

### Verified
- **Fail-Closed Production Configuration**: `Settings` (`APP_ENV=production`) rejects `DEBUG=True`, `DEMO_STAFF_LOGIN_ENABLED=True`, `RATE_LIMIT_ENABLED=False`, `sqlite*` `DATABASE_URL`, wildcard `*` in `CORS_ORIGINS`, weak/short/missing `JWT_SECRET` (`< 32` chars or placeholders), and properly percent-encodes `POSTGRES_USER`/`POSTGRES_PASSWORD`.
- **Backend Regression & Security Suite**: `cd backend; python -m pytest -q` -> **`143 passed, 1 warning in 140.93s`**.
- **Frontend Lint & Production Build**: `cd frontend; npm run lint; npm run build` -> `eslint .` exited `0`; `vite build` transformed `2350` modules cleanly.
- **SQLite Integrity & Alembic Head**: `0009_m7_user_token_version (head)`; `PRAGMA integrity_check` = `ok`; `hospitals: 7`; `users_count: 12` (all existing accounts preserved).
- **ML Artifact & Predictor**: `ml_service.is_available` = `True`; `AccidentDetectionML/models/accident_detection_final.pkl` untouched.
- **Static Container & Nginx Manifests**: Verified `.dockerignore`, `backend/Dockerfile` (`ml_module` + `models`, non-root `USER sern`, `HEALTHCHECK`, `--proxy-headers`), `frontend/Dockerfile`, `frontend/nginx.conf` (`try_files $uri $uri/ /index.html;`, `/api/ws` WS upgrade headers), and `docker-compose.yml`.

### Partially Verified
- **PostgreSQL `SpatialService` Savepoint Recovery**: Savepoint fallback (`with db.begin_nested():`) verified in `test_spatial_service_savepoint_recovery_when_postgis_fails` via mocked `ST_Distance` SQL failure against SQLAlchemy session, but **not** against a live `psycopg2` + PostgreSQL 16 engine.

### Unverified (Blocked by Host Environment)
- **Live Docker Compose Build & Container Startup**: `docker compose build` and `docker compose up -d` could not run (`docker` unavailable).
- **Live Backend Container Healthcheck & ML Load Inside `python:3.11-slim`**: Unverified at runtime.
- **Live Frontend Nginx SPA Fallback & `/api/ws` WebSocket Proxying**: Unverified at runtime.
- **Live PostgreSQL Alembic `0001..0009` Upgrade/Downgrade**: Unverified against PostgreSQL 16 (`psql`/`psycopg2` unavailable).
- **Containerized End-to-End Browser Workflows**: Unverified against Docker + Nginx + PostgreSQL stack.

---

## 3. Reproducible Verification Procedure (For Docker + PostgreSQL Staging/CI Host)

1. **Create isolated staging `.env` (outside Git)** with strong secrets:
   - `POSTGRES_USER=sern`, `POSTGRES_PASSWORD=<strong-random-password>`, `POSTGRES_DB=sern_staging`
   - `JWT_SECRET=<>=32-char-random-secret>`
   - `CORS_ORIGINS=["http://localhost"]`
2. **Build & Start Stack**:
   ```bash
   docker compose build
   docker compose up -d
   ```
3. **Verify Migrations, Health & ML**:
   ```bash
   docker compose exec backend alembic current   # expect 0009_m7_user_token_version (head)
   curl -fsS http://localhost/api/health       # expect status=healthy, database=connected, ml_model_loaded=true
   ```
4. **Verify Nginx SPA Fallback & WebSocket Upgrade**:
   - Load `http://localhost/staff-login` directly (HTTP `200`, React SPA rendered).
   - Bootstrap initial production Administrator once:
     ```bash
     docker compose exec backend python -m app.cli.bootstrap_admin --name "SERN Admin" --email admin@org.example --credential-id ADMIN-HQ-01
     ```
   - Sign in, confirm WebSocket connection upgrades (`101 Switching Protocols`) via `/api/ws?ticket=...`, and verify RBAC across roles.
5. **Tear Down**:
   ```bash
   docker compose down -v
   ```
