# SERN2 — Hospital Staff Directory & Account Management Implementation Report

## Summary

Implemented administrator-controlled **Hospital Staff Directory & Account Management** inside the existing **Hospital Staff** tab of the Administrator Portal (`SERN2` only; original `SERN` and `AccidentDetectionML` untouched), covering:

1. **Hospital Staff Directory**: Lists all `Hospital Staff` accounts with search by name/email, filter by hospital, filter by status (`All Statuses`, `Active`, `Deactivated`), clear filters, and refresh directory, without exposing `password_hash`, `token_version`, or session tokens.
2. **Reset Password**: Administrator-only password reset supporting either a custom password (validated for `>= 8` characters with at least one letter and one number/symbol) or a server-generated secure temporary password displayed once with copy support. Hashes passwords with Argon2id, increments `users.token_version` to immediately revoke active HTTP and WebSocket sessions, and preserves `email`, `role`, and `hospital_id`.
3. **Deactivate / Reactivate Account**: Confirmation dialogs with optional audit reason. Deactivating sets `is_active = False`, blocks login, increments `token_version` to revoke active sessions, and preserves the user record and `hospital_id`. Reactivating verifies that the assigned hospital is `APPROVED` and `is_active = True` before restoring portal access.
4. **Immutable Audit Logging**: Records `HOSPITAL_STAFF_PASSWORD_RESET`, `HOSPITAL_STAFF_DEACTIVATED`, and `HOSPITAL_STAFF_REACTIVATED` in `AuditLog` without storing plaintext passwords or Argon2id hashes.

## Backend Changes

- `backend/app/models/user.py`: Added `token_version` (`Integer`, `nullable=False`, `default=0`, `server_default="0"`).
- `backend/alembic/versions/0009_m7_user_token_version.py`: Reversible Alembic migration adding `users.token_version`.
- `backend/app/routes/auth.py` & `backend/app/services/websocket_manager.py`: Embedded `"tv": db_user.token_version or 0` in DB staff JWTs and enforced `token_version` matching on HTTP authentication and WebSocket connections.
- `backend/app/schemas/hospital_staff.py`: Added `HospitalStaffMemberResponse`, `HospitalStaffDirectoryListResponse`, `StaffPasswordResetRequest`, `StaffPasswordResetResponse`, `StaffAccountStatusRequest`, and `StaffAccountStatusResponse`.
- `backend/app/services/staff_invitation_service.py`: Added `list_hospital_staff_accounts`, `reset_hospital_staff_password`, and `set_hospital_staff_status`.
- `backend/app/routes/hospital_staff_v1.py`: Added:
  - `GET /api/v1/hospital-staff/accounts`
  - `POST /api/v1/hospital-staff/accounts/{user_id}/reset-password`
  - `PATCH /api/v1/hospital-staff/accounts/{user_id}/status`

## Frontend Changes

- `frontend/src/services/operationsService.js`: Added `listHospitalStaffAccounts`, `resetHospitalStaffPassword`, and `updateHospitalStaffAccountStatus`.
- `frontend/src/components/portal/admin/AdminHospitalStaffPanel.jsx`: Added the **Hospital Staff Directory** table, search/hospital/status filters, one-time temporary password banner with clipboard copy, **Reset Staff Password** modal, and **Deactivate / Reactivate Staff Account** confirmation modal.

## Verification Results

- **Alembic migration & head**: `0009_m7_user_token_version (head)` verified via upgrade -> downgrade -> upgrade cycle and `python -m alembic current`.
- **SQLite integrity & existing accounts**: `PRAGMA integrity_check` returned `ok`. Existing `Hospital Staff` rows preserved (`#11` `hosp@sern.com` bound to `HOSP-BLR-01`, `#12` `sparsh@sern.com` bound to `HOSP-BLR-03`, both `is_active = 1`). Backup saved at `backend/backups/sern.db.pre_staff_management.bak`.
- **Backend tests (`python -m pytest -q`)**: `134 passed` (`0` failed), including `test_hospital_staff_directory_password_reset_and_deactivation` in `backend/tests/test_m7_hospital_staff_onboarding.py`.
- **Frontend checks (`npm run lint` & `npm run build`)**: `eslint .` exited `0` and `vite build` succeeded (`2350` modules transformed).
