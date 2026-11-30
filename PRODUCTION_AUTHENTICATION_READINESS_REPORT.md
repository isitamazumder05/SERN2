# SERN2 — Production Authentication Readiness Report

**Project:** SERN2 (`C:\Users\ISITA\OneDrive\Desktop\SERN2`)  
**Authentication Codebase Status:** **IMPLEMENTED & VERIFIED ON HOST (`143 passed`)**  
**Overall Deployment Verdict:** **NOT READY** (pending live Docker + PostgreSQL runtime verification documented in `M8_CLOSURE_REPORT.md`).

---

## 1. Production Authentication Audit & Implementation Matrix

| Requirement | Status | Implementation & Evidence |
|---|---|---|
| **One-time initial Administrator bootstrap** | **VERIFIED** | Implemented `backend/app/services/admin_bootstrap_service.py` and `backend/app/cli/bootstrap_admin.py` (`python -m app.cli.bootstrap_admin`). Enforces `>= 12`-char complex password, Argon2id hashing, `ADMIN_BOOTSTRAP_CREATED` audit log without password leakage, and fails closed (`AdminBootstrapConflictError`) if any `Administrator` already exists. Tested in `test_one_time_initial_admin_bootstrap_and_fail_closed_repeat`. |
| **No hardcoded production credentials** | **VERIFIED** | `config.py` rejects weak/placeholder `JWT_SECRET` (`< 32` chars or known defaults) and `DEMO_STAFF_LOGIN_ENABLED=True` in `APP_ENV=production`. |
| **No automatic default production accounts** | **VERIFIED** | `backend/app/database/seed.py` seeds only ambulances and hospitals (`DEFAULT_AMBULANCES`, `DEFAULT_HOSPITALS`), never users or administrators. |
| **Production Hospital Staff provisioning** | **VERIFIED** | `POST /api/v1/hospital-staff/invitations` + `/activate` (token-based Argon2id onboarding) works in production; dev direct provisioning `POST /api/v1/hospital-staff/accounts` fails closed (`403`) when `APP_ENV=production` and `DEMO_STAFF_LOGIN_ENABLED=False`. Tested in `test_dev_direct_hospital_provisioning_rejected_in_production`. |
| **Production Ambulance Staff provisioning** | **VERIFIED** | Added `POST /api/v1/ambulances/staff/accounts` and `GET /api/v1/ambulances/staff/accounts` in `fleet_v1.py` / `fleet_service.py` (`schemas/fleet_staff.py`). Administrator-only, enforces `APPROVED` active ambulance binding, Argon2id hashing, and `AMBULANCE_STAFF_PROVISIONED` audit log. Tested in `test_ambulance_staff_provisioning_password_reset_and_deactivation`. |
| **Password reset & session revocation** | **VERIFIED** | Supported for both **Hospital Staff** (`/api/v1/hospital-staff/accounts/{id}/reset-password`, `/status`) and **Ambulance Staff** (`/api/v1/ambulances/staff/accounts/{id}/reset-password`, `/status`). Increments `users.token_version` (`"tv"` claim checked on HTTP & WebSocket auth) and logs immutable `AuditLog` entries without passwords/hashes. |
| **Dev/demo login & dev provisioning rejected in production** | **VERIFIED** | `Settings` fails closed at startup if `DEMO_STAFF_LOGIN_ENABLED=True` in `APP_ENV=production`; `_authenticate_demo_staff` rejects demo login (`403`) when disabled; `provision_direct_staff` rejects dev-only hospital provisioning (`403`) in production. |
| **Existing demo accounts reviewed safely (no deletion/conversion)** | **VERIFIED** | Inspected `backend/sern.db` `users` (`12` rows total, including `#9 admin@sern.com`, `#10 ambu@sern.com` on `AMB-002`, `#11 hosp@sern.com` on `HOSP-BLR-01`, `#12 sparsh@sern.com` on `HOSP-BLR-03`) — all preserved untouched with `is_active = 1`. Fixed `auth.py` so `demo_emails` only excludes accounts when `DEMO_STAFF_LOGIN_ENABLED is True`. |
| **Role & resource binding protection** | **VERIFIED** | Fail-closed `require_roles(...)`, unit-scoped Ambulance endpoints, hospital-scoped Hospital endpoints, and `token_version` enforcement across HTTP and WebSocket channels preserved across M1–M9. |
| **PostgreSQL / Docker runtime login verification** | **UNVERIFIED** | Blocked by absence of `docker` and `psql` on this host (`M8_CLOSURE_REPORT.md`). |

---

## 2. Final Regression Results

- `cd backend; python -m pytest -q`: **`143 passed, 1 warning in 140.93s`**
- `cd frontend; npm run lint; npm run build`: **`eslint .` exited `0`; `vite build` clean (`2350` modules)**
- `cd backend; python -m alembic current`: **`0009_m7_user_token_version (head)`**
- SQLite `PRAGMA integrity_check`: **`ok`** (`hospitals: 7`, `users_count: 12`)
- `ml_service.is_available`: **`True`**
