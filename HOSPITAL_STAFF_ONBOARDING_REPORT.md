# SERN 2.0 — Hospital Staff Account Onboarding & Secure Activation Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Existing Authentication & Staff Management Audit

- **User & Password Hashing**: [User](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/user.py) stores `email`, `password_hash`, `role`, `credential_id`, `is_active`, `ambulance_id`, `hospital_id`. Passwords use **Argon2id** (`hash_password` / `verify_and_check_rehash` in `app/utils/passwords.py`), and `POST /api/auth/staff-login` supports database-backed staff accounts via `email`, `password`, `role="Hospital Staff"`, and `credential_id` (`hospital_code`).
- **Existing Staff Binding**: `POST /api/v1/hospitals/{hospital_id}/assign-staff` and `GET /api/v1/resource-requests/staff-candidates` already supported binding/reassigning existing `Hospital Staff` accounts, but no workflow existed for Administrators to invite and activate **new** Hospital Staff accounts.
- **Email Gateway Status**: Inspected [config.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/config.py) (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`). Verified `SMTP_CONFIGURED: False` in local development (`SMTP_USER` / `SMTP_PASSWORD` are unset).

---

## 2. Database Findings & Existing Hospital-to-Staff Mapping (`backend/sern.db`)

All existing records were preserved intact (Apollo Hospital `HOSP-BLR-07` and User `#11` `hosp@sern.com` untouched; no fake staff accounts or fabricated capacity created):

- **`HOSP-BLR-07` — Apollo Hospital**: Bound to Hospital Staff `#11` (`hosp@sern.com`).
- **`HOSP-BLR-01` through `HOSP-BLR-06`** (`SPARSH Hospital RR Nagar`, `Victoria Hospital & Trauma Care`, `Apollo Hospitals Bannerghatta`, `Manipal Hospital Whitefield`, `Bowring & Lady Curzon Hospital`, `Fortis Hospital Cunningham`): **No assigned staff accounts** (`registered_by_user_id = None`).

---

## 3. Invitation Architecture & Security Controls

- **Model & Storage**: [HospitalStaffInvitation](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/models/hospital_staff_invitation.py) stores `hospital_id`, `staff_name`, `staff_email`, `token_hash` (SHA-256 hex digest of `secrets.token_urlsafe(32)`), `status` (`PENDING`, `ACTIVATED`, `EXPIRED`, `REVOKED`), `expires_at` (`STAFF_INVITE_EXPIRE_HOURS=48`), and `delivery_mode` (`SMTP_EMAIL` vs `MANUAL_DEV_LINK`).
- **Token Security**:
  - Raw tokens are **never** stored in the database, audit logs, ordinary logs, or browser storage.
  - When SMTP is unconfigured and `APP_ENV != "production"`, `one_time_activation_url` is returned **once** on `POST /invitations` or `POST /reissue` for manual Administrator delivery, and `None` in `GET` list/detail responses or production environments.
  - Activation (`StaffInvitationActivateRequest` with `extra="forbid"`) accepts only `token` and `password` (`>= 8` chars), hashes with Argon2id, assigns `role="Hospital Staff"`, binds `hospital_id` & `credential_id=hospital.hospital_code` server-side, and immediately marks the invitation `ACTIVATED` (rejecting replay, expired, revoked, and malformed tokens).
- **Rate Limiting & Audit Logging**:
  - Rate-limited via `RateLimiterService` (`staff_invite_create`, `staff_invite_reissue`, `staff_invite_validate`, `staff_invite_activate`).
  - Immutable `AuditLog` entries recorded for `HOSPITAL_STAFF_INVITATION_CREATED`, `HOSPITAL_STAFF_INVITATION_REVOKED`, `HOSPITAL_STAFF_INVITATION_REISSUED`, `HOSPITAL_STAFF_ACCOUNT_ACTIVATED`, and `HOSPITAL_STAFF_BINDING_ESTABLISHED` without secrets.

---

## 4. API Endpoints Added

Mounted under `/api/v1/hospital-staff` ([hospital_staff_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospital_staff_v1.py)):
- `GET /api/v1/hospital-staff/overview` (`Administrator` only)
- `POST /api/v1/hospital-staff/invitations` (`Administrator` only, rate-limited)
- `GET /api/v1/hospital-staff/invitations` & `GET /api/v1/hospital-staff/invitations/{id}` (`Administrator` only)
- `POST /api/v1/hospital-staff/invitations/{id}/revoke` (`Administrator` only)
- `POST /api/v1/hospital-staff/invitations/{id}/reissue` (`Administrator` only, rate-limited)
- `GET /api/v1/hospital-staff/activate/validate?token=...` (Public, rate-limited)
- `POST /api/v1/hospital-staff/activate` (Public, rate-limited)
- `GET /api/v1/hospital-staff/my-hospital` (`Hospital Staff` only)

---

## 5. Frontend Changes

- [AdminHospitalStaffPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminHospitalStaffPanel.jsx) & [AdminPortal.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/AdminPortal.jsx) — added **Hospital Staff** tab with KPI counts (approved hospitals, with/missing staff, pending invitations, activated accounts, expired/revoked), hospital staff binding table, invitation creation form, one-time activation link box, revoke/reissue actions, and existing staff reassignment.
- [HospitalStaffActivationPage.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/auth/HospitalStaffActivationPage.jsx) & [App.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/App.jsx) — added `/activate-staff?token=...` route validating the token, displaying the bound hospital name/code, letting invited staff set their own password, and directing them to `/staff-login`.
- [authService.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/authService.js) & [operationsService.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/operationsService.js) — added invitation & activation API helpers.

---

## 6. Migration & Backup Details

- **Backup**: `backend/backups/sern.db.pre_hospital_staff_invitations.bak`
- **Migration**: [0008_m7_hospital_staff_invitations.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/alembic/versions/0008_m7_hospital_staff_invitations.py) (`upgrade` → `downgrade 0007_m7_resource_onboarding` → `upgrade head` verified cleanly).

---

## 7. Verification Results

- **Backend (`python -m pytest -q`)**: `132 passed, 1 warning` (including [test_m7_hospital_staff_onboarding.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_hospital_staff_onboarding.py) covering invitation creation, invalid/unapproved hospitals, duplicate emails, Argon2id activation, tamper rejection, replay/expired/revoked/malformed tokens, staff login, `/my-hospital`, capacity updates, `403` cross-hospital isolation, audit logging, plus all M1–M7 & M6.1 tests).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Build (`npm run build`)**: Passed (`2,350` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`; Alembic head: `0008_m7_hospital_staff_invitations (head)`.

---

## 8. Remaining Manual Configuration

- **Email Gateway (SMTP)**: Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM_EMAIL` in `backend/.env` (and set `FRONTEND_BASE_URL` to your deployed frontend origin) to enable automatic email delivery in production; until then, invitations operate in explicit `MANUAL_DEV_LINK` mode in local development.
- **Restart Local Backend**: Restart `uvicorn` so it loads the new `/api/v1/hospital-staff` endpoints and `0008` schema.
