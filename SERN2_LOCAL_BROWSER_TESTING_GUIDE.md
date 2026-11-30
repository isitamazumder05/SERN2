# SERN 2.0 — Local Browser Testing & Demo Access Guide

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  

---

## 1. Local Startup Commands & URLs

> **Important:** If the backend (`uvicorn`) was already running before the latest `.env` or code updates, restart it so `Settings` and the new `/api/v1/resource-requests` routes load cleanly.

### Backend (FastAPI + Uvicorn)
Run from `C:\Users\ISITA\OneDrive\Desktop\SERN2`:
```powershell
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```
- **API Base URL:** `http://127.0.0.1:8000/api`
- **Health Check:** `http://127.0.0.1:8000/api/health` (expected: `"status": "healthy"`, `"database": "connected"`, `"ml_model_loaded": true`)
- **Swagger UI:** `http://127.0.0.1:8000/docs`

### Frontend (React + Vite)
Run from `C:\Users\ISITA\OneDrive\Desktop\SERN2\frontend`:
```powershell
npm run dev
```
- **Frontend URL:** `http://localhost:5173`
- **Staff Login URL:** `http://localhost:5173/staff-login`
- **Citizen Login / Registration:** `http://localhost:5173/login` and `http://localhost:5173/register`

*(Vite proxies `/api` to `http://127.0.0.1:8000` automatically via `frontend/vite.config.js`.)*

---

## 2. Local Development Demo Staff Credentials

Local demo authentication is enabled (`DEMO_STAFF_LOGIN_ENABLED=True`, `APP_ENV=development`) in `backend/.env` using Argon2id password hashing on user provisioning. *(Never use these demo credentials in production.)*

| Portal Role | UI Role Selection | Email | Password | Role Identifier | DB Binding |
|---|---|---|---|---|---|
| **Administrator** | `Administrator` | `admin@sern.com` | `admin@123` | `ADMIN01` | Command Admin (`None`) |
| **Ambulance Staff** | `Ambulance Paramedic / Fleet Staff` | `ambu@sern.com` | `ambu_sern@123` | `AMB-001` | Bound to `ambulance_id=1` (`AMB-001`) |
| **Hospital Staff** | `Hospital Trauma Unit Desk` | `hosp@sern.com` | `hosp_sern@123` | `HOSP-BLR-01` | Bound to `hospital_id=1` (`SPARSH Hospital RR Nagar`) |

- **Public Citizen:** Register a new citizen account at `http://localhost:5173/register` or sign in with an existing citizen account at `http://localhost:5173/login`.

---

## 3. Portal Tab Visibility by Role

- **Administrator (`AdminPortal`):**
  - `Operations Map`
  - `Incident Queue` *(displays `SIMULATED` badge on simulator candidates)*
  - `AI Simulator` *(AI Accident Detection Simulator)*
  - `Dispatch Simulator`
  - `Resource Onboarding` *(Unified Ambulance & Hospital Coordination Center)*
  - `Fleet & Hospitals`
  - `Analytics & Audits`
- **Ambulance Staff (`AmbulancePortal`):**
  - `Active Mission`
  - `Unit Status & GPS`
  - `Registration & Status` *(Submit new unit request, track approval status, respond to more-info requests)*
  - `Alerts`
- **Hospital Staff (`HospitalPortal`):**
  - `Incoming Cases`
  - `Bed Capacity` *(gated until Administrator `APPROVED`)*
  - `Registration & Status` *(Submit hospital registration request, track approval status, respond to more-info requests)*
  - `Hospital Alerts`
- **Public Citizen (`CitizenPortal`):**
  - Incident submission & tracking only (no access to staff resource onboarding or AI simulator controls).

---

## 4. Manual Browser Testing Checklist (All 4 Portals)

### A. Ambulance Portal (`ambu@sern.com` / `AMB-001`)
1. Sign in at `/staff-login` as **Ambulance Paramedic / Fleet Staff** with `AMB-001`.
2. Confirm unit `AMB-001` loads in **Unit Status & GPS**.
3. Open **Registration & Status** tab and submit a new unit request (e.g., `KA-01-RR-9002`, `AMB-008`, `RAPID_RESPONSE`, base location, coordinates, contact details).
4. Verify the new request starts as `SUBMITTED` and `Active: No` (not immediately dispatchable).
5. On `AMB-001`, test reporting GPS coordinates and toggling `Mark Available` / `Place On Hold`.

### B. Hospital Portal (`hosp@sern.com` / `HOSP-BLR-01`)
1. Sign in at `/staff-login` as **Hospital Trauma Unit Desk** with `HOSP-BLR-01`.
2. Confirm `SPARSH Hospital RR Nagar` loads.
3. Open **Bed Capacity**, update General/ICU/Trauma counts, and click **Publish Confirmed Capacity**; verify the snapshot appears in **Capacity Audit Snapshots**.
4. Open **Registration & Status**, submit a new hospital registration request (e.g., `HOSP-BLR-99`), and confirm it starts as `SUBMITTED` and `Active: No`.

### C. Administrator Portal (`admin@sern.com` / `ADMIN01`)
1. Sign in at `/staff-login` as **Administrator** with `ADMIN01`.
2. **Resource Onboarding Coordination (`Resource Onboarding` tab):**
   - Filter by `AMBULANCE` / `HOSPITAL` and `SUBMITTED`.
   - Select the submitted request, enter a prompt, and click **Request More Info** (`MORE_INFORMATION_REQUESTED`).
   - Switch back to Ambulance/Hospital portal → **Registration & Status** → verify the prompt and submit a reply (`respond-info`), confirming status moves to `PENDING_REVIEW`.
   - Return to **Resource Onboarding** → **Approve** (or **Reject** with mandatory reason) → optionally bind an authorized staff user via **Bind Staff** → inspect the **Request History & Coordination Timeline**.
3. **AI Accident Detection Simulator (`AI Simulator` tab):**
   - Test **Normal Smooth Driving** and **Sudden Hard Braking (Near-Miss)** → click **Transmit Sensor Data & Run AI Model** → verify `NO CRASH DETECTED` and zero incident candidates created.
   - Test **Severe High-Speed Collision** and **Rollover Crash** → verify `CRASH DETECTED (ADVISORY)` with real probability and threshold, and a `SIMULATED` candidate created in `PENDING_VERIFICATION` (no automatic emergency or dispatch).
   - Click **Review in Incident Queue** → confirm the `SIMULATED` badge is visible → explicitly **Verify** or **Reject** as Administrator.
4. **Operations, Dispatch & Audits:**
   - Verify **Dispatch Simulator** previews OSM road-network routes without mutating state until **Approve & Execute Dispatch** is clicked.
   - Verify **Analytics & Audits** displays audit entries for all onboarding and simulator actions.

### D. Public Citizen Portal (`/register` or `/login`)
1. Sign in as a **Public Citizen**.
2. Confirm only Citizen incident reporting and personal incident status tracking are visible (no staff onboarding, fleet, hospital admin, or AI simulator tabs).
3. Submit a test citizen incident with coordinates and verify it appears in **My Incidents**.
