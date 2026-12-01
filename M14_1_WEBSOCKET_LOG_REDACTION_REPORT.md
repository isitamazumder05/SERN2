# SERN2 M14.1 — WebSocket Ticket Log Redaction Report

**Project:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Branch:** `staging/m1-m12-verification` (local uncommitted changes; no commit, push, merge, or deploy performed)

---

## 1. Root Cause

1. **Nginx Access Logs (`frontend/nginx.conf`)**: Nginx's default `combined` log format records `$request` verbatim, logging the full query string on WebSocket handshakes (`"GET /api/ws?ticket=<raw_ticket> HTTP/1.1"`).
2. **Uvicorn / Backend Access Logs (`uvicorn.access`)**: Uvicorn's access logger passes the full path + query string (`args[2] = "/api/ws?ticket=<raw_ticket>"`) via `record.args` to a `propagate=False` logger, causing raw single-use WebSocket ticket values to appear in backend container logs captured by `staging-compose.log`.
3. Application loggers in `ws.py`, `ws_ticket_service.py`, and `websocket_manager.py` did not log raw ticket values.

---

## 2. Files Changed

| File | Change & Purpose |
|---|---|
| `backend/app/utils/log_redaction.py` | Added `redact_sensitive_query_params()`, `SensitiveQueryParamFilter` (redacting `ticket`, `token`, `access_token`, `password`, and `secret` query values in both `record.msg` and `record.args`), and `install_sensitive_log_filters()` (attached idempotently to root, `uvicorn`, `uvicorn.access`, `uvicorn.error`, `sern`, and `httpx` loggers and their handlers). |
| `backend/app/main.py` | Called `install_sensitive_log_filters()` during logging initialization and inside `lifespan` startup so Uvicorn's `uvicorn.access` handler is covered after ASGI boot. |
| `frontend/nginx.conf` | Added `map $request_uri $redacted_request_uri` and `log_format sern_redacted` (`"$request_method $redacted_request_uri $server_protocol" ... rt=$request_time`), applied via `access_log /var/log/nginx/access.log sern_redacted;`. Preserves HTTP method, path, non-sensitive query params, status, bytes, user agent, and response time while redacting sensitive query parameters to `[REDACTED]`. |
| `backend/tests/test_m9_full_system_integration.py` | Added `test_m14_websocket_ticket_redacted_from_backend_and_nginx_logs` verifying Uvicorn-style `LogRecord` redaction, live `/api/ws/ticket` + `/api/ws?ticket=...` connection with `caplog` verification, and `frontend/nginx.conf` redacted log directives. |

---

## 3. Tests Executed & Actual Results

- **Backend full pytest suite (`cd backend; python -m pytest -q`)**: **`148 passed, 3 warnings in 169.11s`** (includes `test_m14_websocket_ticket_redacted_from_backend_and_nginx_logs`, WebSocket RBAC/ticket/revocation tests, and security tests).
- **Frontend ESLint & Vite production build (`cd frontend; npm run lint; npm run build`)**: **`eslint .` exited `0`; `vite build` transformed `2350` modules in `1m 1s`**.
- **Alembic & SQLite integrity (`cd backend; python -m alembic current` + SQLite check)**: **`0009_m7_user_token_version (head)`**, `PRAGMA integrity_check = ok`, `hospitals: 7`, `users: 12` preserved untouched.
- **Docker Compose Staging & Playwright Browser E2E**: **Not executed locally** (Docker, PostgreSQL, and Playwright are unavailable on this Windows host; `nginx.conf` and `uvicorn.access` runtime container logs will be verified on the next authorized CI staging run).

---

## 4. Remaining Limitations

1. Because Docker and Nginx are not installed on this Windows host, `nginx -t` and live `staging-compose.log` inspection against the running container stack have not yet executed locally and await the next authorized push to `staging/m1-m12-verification`.
2. In `frontend/nginx.conf`, the `map $request_uri $redacted_request_uri` regex redacts the first sensitive parameter in a single URL (`ticket`, `token`, `access_token`, `password`, or `secret`), which covers `/api/ws?ticket=...` and `/api/ws?token=...`; if multiple sensitive query params were ever combined on one URL, backend `SensitiveQueryParamFilter` still redacts all of them globally.
