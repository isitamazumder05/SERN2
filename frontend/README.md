# SERN 2.0 — Frontend (Phase 1: Landing, Theme, Auth & Registration)

React + Vite single-page frontend for **SERN 2.0**, integrated with the FastAPI backend in `../backend`.

## Environment Configuration

Copy `.env.example` to `.env` if you need to override the backend API URL:

```powershell
Copy-Item .env.example .env
```

- `VITE_API_BASE_URL` (default: `/api`, proxied by Vite dev server to `http://127.0.0.1:8000`)
- `VITE_DEV_PROXY_TARGET` (optional Vite dev proxy override, default: `http://127.0.0.1:8000`)

## Commands

```powershell
# Install dependencies
npm install

# Run local development server
npm run dev

# Lint source files
npm run lint

# Build production bundle
npm run build
```

## Demonstration Staff Authentication Notice

Staff login (**Ambulance Paramedic / Fleet Staff**, **Hospital Trauma Unit Desk**, and **Administrator**) validates against **server-side environment-configured demo credentials** via `POST /api/auth/staff-login`.
- No demo credentials are stored in frontend source code.
- Staff accounts are for initial demonstration only and are not production authentication.
- Public self-registration is strictly restricted to the **Citizen / User** portal (`Public Citizen` role).
