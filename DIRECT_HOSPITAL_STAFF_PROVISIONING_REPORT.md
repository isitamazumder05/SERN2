# SERN 2.0 — Direct Hospital Staff Provisioning Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Summary

Added direct Administrator-controlled **Hospital Staff Account Provisioning** for local development and demonstrations (`APP_ENV=development` or `DEMO_STAFF_LOGIN_ENABLED=True`) so Administrators can create active, Argon2id-hashed Hospital Staff accounts bound directly to any approved hospital without configuring SMTP, personal email, or manual activation links.

Existing invitation records, migration `0008_m7_hospital_staff_invitations`, `HOSP-BLR-07` (`Apollo Hospital` / `hosp@sern.com`), and all existing database records remain untouched.

---

## 2. Files Changed

### Backend
- [backend/app/schemas/hospital_staff.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/schemas/hospital_staff.py) — added `DirectHospitalStaffCreateRequest` (`extra="forbid"`, `hospital_id`, `staff_name`, `staff_email`, `password >= 8 chars`) and `DirectHospitalStaffCreateResponse` (no `password_hash`).
- [backend/app/services/staff_invitation_service.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/services/staff_invitation_service.py) — added `StaffInvitationService.provision_direct_staff()`:
  - Fails closed (`403`) if `APP_ENV != "development"` and `DEMO_STAFF_LOGIN_ENABLED is not True`.
  - Validates target hospital is `APPROVED` and `is_active`.
  - Rejects duplicate emails (`409`) and hospitals that already have an assigned staff account (`409`).
  - Hashes password with **Argon2id** (`hash_password`), assigns `role="Hospital Staff"`, binds `hospital_id` and `credential_id=hosp.hospital_code`, activates immediately, and records `HOSPITAL_STAFF_DIRECT_PROVISIONED` and `HOSPITAL_STAFF_BINDING_ESTABLISHED` in `AuditLog` without plaintext passwords.
- [backend/app/routes/hospital_staff_v1.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/app/routes/hospital_staff_v1.py) — added `POST /api/v1/hospital-staff/accounts` (`Administrator` only, rate-limited).

### Frontend
- [frontend/src/services/operationsService.js](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/services/operationsService.js) — added `provisionHospitalStaffAccount(token, payload)`.
- [frontend/src/components/portal/admin/AdminHospitalStaffPanel.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/portal/admin/AdminHospitalStaffPanel.jsx) — updated the primary form to **Create Hospital Staff Account** (Target Approved Hospital, Staff Name, Staff Email, Initial Password), clearing password state immediately on submit and preserving existing hospital-staff binding/reassignment and any historical invitations.

### Tests
- [backend/tests/test_m7_hospital_staff_onboarding.py](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/backend/tests/test_m7_hospital_staff_onboarding.py) — added `test_direct_hospital_staff_provisioning_dev_only_and_security`.

---

## 3. Verification Results

- **Backend (`python -m pytest -q`)**: `133 passed, 1 warning` (including direct provisioning, Argon2id verification, `/staff-login`, `/my-hospital`, `403` cross-hospital isolation, duplicate email/hospital rejection, non-admin rejection, production-mode fail-closed rejection, audit logging without plaintext passwords, and all M1–M7 & invitation tests).
- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Build (`npm run build`)**: Passed (`2,350` modules transformed).
- **SQLite Integrity (`PRAGMA integrity_check`)**: `ok`; Alembic head: `0008_m7_hospital_staff_invitations (head)`.
