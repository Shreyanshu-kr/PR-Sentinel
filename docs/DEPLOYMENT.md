# PR Sentinel — Production Deployment Guide (Provider-Neutral)

This guide covers deploying **PR Sentinel** securely to any HTTPS-capable hosting platform. No specific cloud provider or hosting vendor has been selected yet; no live production deployment exists at this stage.

All environment variable names below are verified directly against `backend/app/core/config.py`, `backend/.env.example`, and `frontend/.env.example`.

---

## 1. Environments at a Glance

| Environment | `ENVIRONMENT` | Security Store | Cookies (`SESSION_COOKIE_SECURE`) | External Services |
|---|---|---|---|---|
| **Local development** | `development` | `InMemorySecurityStore` (default) or local Redis (`REDIS_URL`) | `false` (HTTP localhost) | Optional `GEMINI_API_KEY`, optional GitHub OAuth app |
| **CI (`ci.yml`)** | `development` (tests) | Disposable `redis:7-alpine` via `TEST_REDIS_URL` | `false` (TestClient) | All external APIs mocked; Playwright mocks `/api/*` |
| **Production** | `production` | **Required** Redis (`REDIS_URL`, prefer `rediss://`) | **`true`** (enforced at startup) | Required GitHub OAuth app, `GEMINI_API_KEY` for AI reviews |

---

## 2. Backend Production Environment Variables

Configure these in your hosting platform's secret manager (never commit `.env` files).

### Mandatory when `ENVIRONMENT=production`

| Variable | Example (placeholder) | Startup Validation |
|---|---|---|
| `ENVIRONMENT` | `production` | Enables strict production guards and HSTS header |
| `BACKEND_CORS_ORIGINS` | `https://app.example.com` | Comma-separated explicit `https://` origins; no `*`, no paths, no localhost/loopback, no credentials |
| `FRONTEND_APP_URL` | `https://app.example.com` | Explicit `https://` URL; no localhost/loopback, no query/fragment |
| `GITHUB_OAUTH_CLIENT_ID` | *(from GitHub OAuth App)* | Non-empty; placeholder values rejected |
| `GITHUB_OAUTH_CLIENT_SECRET` | *(secret manager)* | Non-empty; placeholder values rejected |
| `GITHUB_OAUTH_REDIRECT_URI` | `https://api.example.com/api/auth/callback` | Explicit `https://` URL with exact path `/api/auth/callback`; no localhost/loopback/unspecified IP |
| `SESSION_COOKIE_SECURE` | `true` | Must be `true` in production |
| `REDIS_URL` | `rediss://:<password>@<host>:6380/0` | Required unless `ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=true` (single-worker only); must use `redis://` or `rediss://` |

### Strongly Recommended / Feature Variables

- `GEMINI_API_KEY` — Server-side only (never expose to Vite). Placeholder values are rejected in production.
- `GEMINI_MODEL` — Defaults to `gemini-2.5-flash`.
- `GITHUB_TOKEN` — Optional server-side token for higher public GitHub API rate limits.
- `REDIS_KEY_PREFIX` — Defaults to `pr_sentinel`. **All worker processes must share the same prefix.**
- `REDIS_SOCKET_TIMEOUT` / `REDIS_CONNECT_TIMEOUT` — Defaults to `2.0` seconds.
- `REDIS_MAX_CONNECTIONS` — Defaults to `20`.
- `SESSION_COOKIE_NAME` — Defaults to `pr_sentinel_session`.
- `SESSION_TTL_SECONDS` — Defaults to `86400` (24 hours).
- `OAUTH_STATE_TTL_SECONDS` — Defaults to `600` (10 minutes).

### Rate Limits, Quotas & Concurrency Defaults

- `RATE_LIMIT_FILE_REVIEWS_PER_MINUTE=10`
- `RATE_LIMIT_REPO_REVIEWS_PER_MINUTE=2`
- `RATE_LIMIT_AUTH_PER_MINUTE=10`
- `RATE_LIMIT_GITHUB_PER_MINUTE=30`
- `DAILY_QUOTA_FILE_REVIEWS=25`
- `DAILY_QUOTA_REPO_REVIEWS=3`
- `DAILY_GEMINI_CALL_BUDGET=200`
- `MAX_CONCURRENT_REVIEWS_PER_USER=2`
- `MAX_CONCURRENT_REVIEWS_GLOBAL=6`
- `REVIEW_LEASE_TTL_SECONDS=180`

> **Single-worker exception:** `ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=true` allows `InMemorySecurityStore` strictly for an intentional single-worker deployment. It does **not** detect or enforce worker count and is unsafe with `--workers > 1`.

---

## 3. GitHub OAuth Application Setup

1. Register a dedicated production **GitHub OAuth App** (do not reuse local dev credentials).
2. Set **Homepage URL** to your exact `FRONTEND_APP_URL` (e.g., `https://app.example.com`).
3. Set **Authorization callback URL** to your exact `GITHUB_OAUTH_REDIRECT_URI` (e.g., `https://api.example.com/api/auth/callback`).
4. Note how session cookies work:
   - OAuth correlation cookie: `pr_sentinel_oauth_state` (`HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/api/auth/callback`).
   - Session cookie: `SESSION_COOKIE_NAME` (`HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`).
   - **Recommendation:** Serve frontend and backend under the same site (or reverse-proxy `/api/*` on the same origin as the frontend) so `SameSite=Lax` cookies are sent cleanly on credentialed `fetch()` requests across all browsers.
5. GitHub OAuth access tokens are used only once server-side to fetch the user profile and are discarded immediately; they are never stored in Redis or sent to the browser.

---

## 4. Redis & Multi-Worker Requirements

- **Tested fact:** `RedisSecurityStore` uses atomic Lua scripts for rate limits, daily UTC quotas, concurrency leases, and Gemini budget reservations. All 5 cross-worker integration tests run against `redis:7-alpine` in GitHub Actions CI.
- **Architecture constraint:** Multi-key Gemini budget Lua scripts target a **single Redis primary** (or managed primary / Sentinel endpoint). **Redis Cluster hash-slot compatibility is NOT claimed.**
- **TLS:** Use `rediss://` for production connections over untrusted or managed cloud networks.
- **Startup & shutdown lifecycle:** When `REDIS_URL` is set, FastAPI calls `PING` during startup lifespan (failing startup if Redis is unreachable — no silent fallback to in-memory storage) and closes owned connection pools on shutdown. Externally injected stores are not closed by FastAPI.
- **Worker crashes:** Concurrency leases expire automatically after `REVIEW_LEASE_TTL_SECONDS` (renewed by a bounded heartbeat while active), preventing permanently stuck concurrency slots.

---

## 5. Frontend Production Build

Set `VITE_API_BASE_URL` at **build time** (Vite embeds `VITE_*` variables into the static bundle):

```powershell
cd frontend
$env:VITE_API_BASE_URL="https://api.example.com"
npm ci
npm run build
```

- Leaving `VITE_API_BASE_URL` unset causes the frontend to send requests to relative `/api/*` (ideal when a reverse proxy serves both SPA and API on the same origin). It never silently targets `localhost`.
- **Never** place `GEMINI_API_KEY`, `GITHUB_TOKEN`, `GITHUB_OAUTH_CLIENT_SECRET`, or `REDIS_URL` in frontend env files.
- Serve `frontend/dist` with SPA fallback routing to `index.html` over HTTPS.

---

## 6. Startup, Health, Readiness & Smoke Tests

**Backend startup (never use `--reload` in production):**
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2
```

**Endpoints:**
- **Liveness:** `GET /api/health` — lightweight process check (does not query Redis). Returns HTTP `200`.
- **Readiness:** `GET /api/ready` — verifies `SecurityStore` availability (`PING` for Redis). Returns HTTP `200` `{"status":"ready","store":"redis"}` or HTTP `503` `{"status":"unavailable","store":"redis"}` without exposing credentials or hostnames.

**Smoke-test commands (replace placeholder URL):**
```bash
curl -fsS https://api.example.com/api/health
curl -fsS https://api.example.com/api/ready
curl -i -X OPTIONS https://api.example.com/api/review/file \
  -H "Origin: https://app.example.com" \
  -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: Content-Type, X-CSRF-Token"
```

Verify that:
- `GET /api/ready` returns `200` with `"store": "redis"`.
- Preflight returns `Access-Control-Allow-Origin: https://app.example.com`, `Access-Control-Allow-Credentials: true`, and allows `X-CSRF-Token`.
- API responses include `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.

---

## 7. Security & Operational Monitoring Recommendations

- **Verified facts:**
  - `validate_production_settings()` rejects missing/placeholder OAuth credentials, placeholder `GEMINI_API_KEY`, `SESSION_COOKIE_SECURE=false`, non-HTTPS/localhost URLs, and invalid callback paths when `ENVIRONMENT=production`.
  - Unhandled exceptions return generic HTTP `500` responses without tracebacks or secrets.
  - `CORSMiddleware` exposes `Retry-After` and `X-Error-Code` only for explicitly allowed origins.
  - Content Security Policy (CSP) is intentionally **not** enforced by the API middleware yet; configure and test any SPA CSP at your static host/reverse proxy with React, Vite, and GitHub OAuth redirects.
- **Recommendations:**
  - Monitor HTTP `503` rates on `/api/ready`, HTTP `429` spikes by `X-Error-Code`, Redis memory/eviction policy (prefer `noeviction` for session/quota keys), and Gemini daily budget usage.
  - Configure reverse-proxy request size limits, TLS 1.2+, and log redaction for cookies and authorization headers.
  - Rotate `GITHUB_OAUTH_CLIENT_SECRET`, `GEMINI_API_KEY`, and Redis credentials periodically.

---

## 8. Troubleshooting Common Startup Errors

| Error | Cause & Fix |
|---|---|
| `InMemorySecurityStore is not allowed in production...` | Set `REDIS_URL` (recommended) or `ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=true` strictly for a single worker. |
| `Unable to connect to the configured Redis service.` | Verify `REDIS_URL` scheme (`redis://`/`rediss://`), firewall rules, password, and TLS settings. |
| `BACKEND_CORS_ORIGINS must use HTTPS in production.` | Use exact `https://` origin(s) with no trailing path or wildcard. |
| `GITHUB_OAUTH_REDIRECT_URI must use exact path '/api/auth/callback'...` | Match your GitHub OAuth App callback URL exactly using `https://`. |
| `SESSION_COOKIE_SECURE must be true in production.` | Remove `SESSION_COOKIE_SECURE=false` or explicitly set `true`. |
| `GITHUB_OAUTH_CLIENT_ID / SECRET must be set to a valid non-placeholder value...` | Replace empty or template values with real OAuth App credentials in your secret manager. |
