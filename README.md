# PR Sentinel

**AI-Powered Code Review & Repository Intelligence Platform**

> Current stage: **Phase 3.6.2 — API Security, Redis Store & Production Deployment Readiness**
> Analyze public GitHub repositories, inspect individual source files, and run authenticated, rate-limited repository-wide or single-file code reviews combining Bandit, local Semgrep rules, and Google Gemini AI.
> See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for provider-neutral production deployment instructions.

---

## Features

### Phase 1 (Initial Setup)
- FastAPI backend with CORS and `GET /api/health` endpoint
- React 19 + TypeScript + Vite + Tailwind CSS v4 frontend
- Vite dev proxy forwarding `/api/*` requests to FastAPI

### Phase 2 (GitHub Repository Integration)
- Strict HTTPS GitHub repository URL parsing and validation
- Public repository metadata retrieval (`GET /api/github/repository`)
- Recursive file tree retrieval with ignored-folder filtering and truncation handling (`GET /api/github/tree`)
- Safe source file retrieval with path traversal protection, file-size limits, and binary content detection (`GET /api/github/file`)
- Dark-themed developer dashboard with:
  - Repository URL input & client-side validation
  - Repository overview card (stars, forks, language, default branch, visibility, last updated)
  - Hierarchical collapsible file explorer with search filter & file-type icons
  - Line-numbered, read-only source code viewer with safe React-node syntax highlighting and copy button

### Phase 3.1 & 3.2 (Gemini AI Code Review Engine)
- Modular `AIReviewProvider` interface (`backend/app/services/ai_provider.py`) so additional AI providers can be added later without rewriting review logic
- `GeminiReviewProvider` (`backend/app/services/gemini_provider.py`) calling the Gemini REST API with `x-goog-api-key` header (never in URL query strings) and structured JSON `responseSchema`
- Language-aware analysis for Python, JavaScript, TypeScript, Java, C, C++, HTML, CSS, SQL, and other languages (cautiously handling ambiguous extensions such as `.h`)
- Finding `evidence` verification (discards findings with missing or fabricated excerpts not present in the submitted source) and `confidence` scoring (`high`, `medium`, `low`)
- Conservative duplicate-finding reduction, severity/confidence case normalization, line-number bounds validation, and prompt-injection resistance
- Single-file review endpoint: `POST /api/review/file`

### Phase 3.3 (Static Analysis Integration: Bandit + Semgrep)
- **Bandit** (`bandit==1.9.4`): Python security scanning via `stdin` using the active venv interpreter (`shell=False`, strict timeout, no temporary files needed)
- **Semgrep** (`semgrep==1.190.0`): Multi-language pattern scanning using **version-controlled local rules** (`backend/app/static_analysis/rules/semgrep.yml`) with metrics/telemetry disabled (`--metrics=off`)
- Safe controlled subprocess environment that strips `GEMINI_API_KEY` and `GITHUB_TOKEN`
- Temporary files for Semgrep live in an isolated temp directory using only an allowlisted language extension and are deleted immediately after scanning
- Every finding carries a `source` field (`gemini`, `bandit`, or `semgrep`) and a `static_analysis` tool-status summary (`completed`, `partial`, `skipped`, `unavailable`, `failed`, `timed_out`)
- If a static scanner is unavailable or times out, Gemini review findings are still returned cleanly
- Bounded file-backed subprocess output capture (`run_bounded_subprocess`) and conservative Semgrep category fallback (`code_quality` + `low` confidence for unknown rules)

### Phase 3.4 (AI Code Review Dashboard)
- Explicit **Review This File** action inside the Source Code Viewer (never triggered automatically on load or file selection)
- Modular review dashboard (`frontend/src/components/review/`): `ReviewSummary`, `ScannerStatus`, `ReviewFilters`, `FindingsList`, `FindingCard`, and `FindingDetail`
- Functional filtering by **Severity**, **Category**, **Source** (`gemini`, `bandit`, `semgrep`), and **Confidence** with match counts and Reset button
- Clickable line references that scroll to and highlight the relevant line in the Source Code Viewer
- Configurable Vite backend proxy via `VITE_API_PROXY_TARGET` (defaults to `http://127.0.0.1:8000`)
- Safe plain-text/code evidence rendering (never `dangerouslySetInnerHTML`) and stale-request cancellation when switching files

### Phase 3.5 (Full Repository AI Code Review)
- Bounded repository-wide review endpoint: `POST /api/review/repository` (runs synchronously with `ThreadPoolExecutor` concurrency limits; no Redis/database required)
- Smart file selection (`backend/app/services/repository_file_selector.py`) excluding `.git`, `node_modules`, `.venv`, `dist`, `build`, `vendor`, lockfiles, minified/generated files, and **secret/credential files** (`.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa`, `credentials.json`, etc.)
- Configurable limits: `REPO_REVIEW_MAX_FILES` (default `10`), `REPO_REVIEW_MAX_FILE_BYTES` (default `64 KB`), `REPO_REVIEW_MAX_TOTAL_BYTES` (default `256 KB`), `REPO_REVIEW_MAX_CONCURRENCY` (default `3`)
- Repository-level aggregation (`severity_counts`, `category_counts`, `findings_by_file`, `skipped_files`, `warnings`, and aggregated `static_analysis` summary)
- Explicit **Review Entire Repository** action with grouped findings, collapsible skipped files, warnings banner, filters, and click-to-open file/line navigation

---

## Project Architecture

```mermaid
flowchart LR
  UI["React Frontend"] --> API["FastAPI Backend"]
  API --> GH["GitHub Repository Integration"]
  GH --> SEL["Repository File Selection"]
  SEL --> AI["Gemini AI Review Provider"]
  SEL --> SA["Bandit + Local Semgrep"]
  AI --> AGG["Validation & Aggregation"]
  SA --> AGG
  AGG --> DASH["Review Dashboard"]
```

```text
PR-Sentinel/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                  # FastAPI app entry point, CORS, routers
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   └── config.py            # Environment-based settings (no hardcoded secrets)
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   ├── github.py            # GitHub Pydantic response models
│   │   │   └── review.py            # AI review request/response models
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── github_service.py    # URL/path validation + GitHub REST API client
│   │   │   ├── ai_provider.py       # Abstract AIReviewProvider + exceptions
│   │   │   ├── gemini_provider.py   # Google Gemini REST API provider
│   │   │   └── review_service.py    # Prompt building, validation & unified findings
│   │   ├── static_analysis/
│   │   │   ├── __init__.py
│   │   │   ├── base.py              # Scanner interface, safe env, evidence extractor
│   │   │   ├── bandit_scanner.py    # Python-only Bandit scanner (stdin)
│   │   │   ├── semgrep_scanner.py   # Local Semgrep scanner (isolated temp dir)
│   │   │   ├── scanner_service.py   # Runs enabled scanners & summarizes status
│   │   │   └── rules/
│   │   │       └── semgrep.yml      # Validated local rules (no --config auto)
│   │   └── api/
│   │       ├── __init__.py
│   │       └── routes/
│   │           ├── __init__.py
│   │           ├── health.py        # GET /api/health
│   │           ├── github.py        # /api/github/* endpoints
│   │           └── review.py        # POST /api/review/file endpoint
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── test_health.py           # Phase 1 health-check tests
│   │   ├── test_github.py           # Phase 2 mocked GitHub integration tests
│   │   ├── test_review.py           # Phase 3.1/3.2 mocked AI review tests
│   │   └── test_static_analysis.py  # Phase 3.3 mocked scanner integration tests
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── tsconfig.app.json
│   ├── tsconfig.node.json
│   ├── vite.config.ts               # Vite + React + Tailwind v4 + /api proxy
│   ├── .env.example
│   └── src/
│       ├── main.tsx
│       ├── index.css
│       ├── vite-env.d.ts
│       ├── types/
│       │   ├── github.ts            # GitHub TypeScript API types
│       │   └── review.ts            # AI review & static-analysis types
│       ├── services/
│       │   ├── githubApi.ts         # GitHub HTTP API client
│       │   └── reviewApi.ts         # Single-file review HTTP API client
│       ├── components/
│       │   ├── github/
│       │   │   ├── RepositoryInput.tsx
│       │   │   ├── RepositoryOverview.tsx
│       │   │   ├── RepositoryExplorer.tsx
│       │   │   └── CodeViewer.tsx
│       │   └── review/
│       │       ├── ReviewDashboard.tsx
│       │       ├── ReviewSummary.tsx
│       │       ├── ReviewFilters.tsx
│       │       ├── ScannerStatus.tsx
│       │       ├── FindingsList.tsx
│       │       ├── FindingCard.tsx
│       │       └── FindingDetail.tsx
│       ├── App.tsx                  # Dashboard layout & state management
│       ├── App.test.tsx             # Repository explorer & race-condition tests
│       └── ReviewDashboard.test.tsx # Review dashboard & filter tests
├── .gitignore
└── README.md
```

---

## Prerequisites (Windows 11)

- **Python 3.11+** (`python --version`)
- **Node.js 20+** and **npm** (`node --version`, `npm --version`)

---

## Setup & Run (Windows PowerShell)

### First-Time Installation

From the **`PR-Sentinel` repository root**:

**Backend:**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
cd ..
```

*(Dependencies in `backend/requirements.txt` are pinned to tested versions for reproducible installs.)*

**Frontend:**
```powershell
cd frontend
npm ci
cd ..
```

*(Use `npm install` instead of `npm ci` if you are adding or updating packages. If PowerShell blocks `Activate.ps1`, run once: `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`.)*

### Run Both Applications (Two PowerShell Windows)

Open both windows in the **`PR-Sentinel` repository root**:

**Window 1 — Backend (FastAPI):**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Window 2 — Frontend (React + Vite):**
```powershell
cd frontend
npm run dev
```

*(Optional: if your backend runs on a port other than `8000`, e.g. `8013`, create `frontend\.env.local` with `VITE_API_PROXY_TARGET=http://127.0.0.1:8013` and restart Vite. Never place `GEMINI_API_KEY` or secrets in frontend env files.)*

Open:
- Frontend Dashboard: `http://localhost:5173`
- API Health Check: `http://127.0.0.1:8000/api/health`
- Swagger API Docs: `http://127.0.0.1:8000/docs`

### Run Tests & Build

From the **`PR-Sentinel` repository root**:

**Backend tests:**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
cd ..
```

**Frontend tests, type-check & production build:**
```powershell
cd frontend
npm test
npm run build
cd ..
```

---

## Browser-Level End-to-End Testing (Playwright)

PR Sentinel uses **Playwright (Chromium)** in addition to Vitest to verify real browser interactions, routing, filtering, line highlighting, stale-response protection, and error handling against mocked API contracts.

```text
frontend/
├── playwright.config.ts
└── e2e/
    ├── fixtures/mockData.ts
    ├── helpers/apiMocks.ts
    ├── app.spec.ts
    ├── repository.spec.ts
    ├── single-file-review.spec.ts
    ├── repository-review.spec.ts
    └── error-handling.spec.ts
```

**Install Chromium (first time on Windows PowerShell):**
```powershell
cd frontend
npm ci
npx playwright install chromium
cd ..
```

**Run Playwright E2E tests:**
```powershell
cd frontend
npm run test:e2e            # Headless Chromium
npm run test:e2e:headed     # Visible browser window
npm run test:e2e:report     # Open HTML test report
cd ..
```

- External GitHub and Gemini API calls are mocked deterministically via `page.route()` — no running backend or API keys are required.
- Vite starts automatically on `http://127.0.0.1:4173` (reusing an existing local server when not in CI).
- GitHub Actions runs the `e2e` job on `main` and `phase-*` pushes and pull requests to `main`, uploading HTML reports and failure traces/screenshots.

---

## API Endpoint Documentation

### `GET /api/health`
Returns basic backend health status and metadata.

### `GET /api/github/repository`
Fetch metadata for a public GitHub repository.
- Query params: `url` (e.g. `https://github.com/pallets/flask`) **or** `owner` + `repo`.
- Errors: `400` invalid URL/params, `404` repo not found/private, `429` rate limit, `504` timeout.

### `GET /api/github/tree`
Fetch the filtered recursive file tree for a repository branch.
- Query params: `url` **or** `owner` + `repo`, optional `branch`.
- Automatically excludes `.git`, `node_modules`, `__pycache__`, `.venv`, `dist`, `build`, etc.
- Reports `truncated` (from GitHub) and `limit_reached` (app cap of 1,000 items by default).

### `GET /api/github/file`
Retrieve a single source file's text content safely.
- Query params: `path` (required, repository-relative POSIX path), `url` **or** `owner` + `repo`, optional `branch`.
- Blocks path traversal (`..`, backslashes, URL-encoded traversal, absolute paths).
- Enforces file-size limit (`256 KB` default) and checks raw bytes for binary/non-UTF-8 content.
- Errors: `400` invalid path/directory, `404` missing file, `413` file too large, `429` rate limit, `504` timeout.

### `POST /api/review/file`
Run an AI code review on a single submitted source file using Gemini.

**Request body:**
```json
{
  "source_code": "def add(a, b):\n    return a + b",
  "file_path": "example.py",
  "language": "python"
}
```

**Response body:**
```json
{
  "summary": "Short explanation of the review",
  "overall_status": "needs_attention",
  "findings": [
    {
      "title": "Potential SQL injection vulnerability",
      "description": "User input appears concatenated directly into a SQL query string.",
      "severity": "high",
      "confidence": "high",
      "category": "security",
      "file_path": "backend/app/example.py",
      "line_number": 25,
      "evidence": "cursor.execute('SELECT * FROM users WHERE name = ' + name)",
      "suggestion": "Use parameterized queries instead.",
      "source": "gemini"
    }
  ],
  "static_analysis": {
    "status": "completed",
    "tools": [
      {
        "name": "bandit",
        "status": "completed",
        "findings_count": 0,
        "message": null
      },
      {
        "name": "semgrep",
        "status": "completed",
        "findings_count": 0,
        "message": null
      }
    ]
  }
}
```

**PowerShell example:**
```powershell
$body = @{
  source_code = "def add(a, b):`n    return a + b"
  file_path   = "example.py"
  language    = "python"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/review/file" `
  -ContentType "application/json" `
  -Body $body | ConvertTo-Json -Depth 5
```

- **Supported languages:** Python, JavaScript, TypeScript, Java, C, C++, HTML, CSS, SQL, plus general review support for other languages. Explicit `language` takes priority; otherwise inferred cautiously from the filename extension.
- **Severity levels:** `critical`, `high`, `medium`, `low` (potential impact of the issue).
- **Confidence levels:** `high` (direct evidence), `medium` (reasonable evidence with some uncertainty), `low` (limited evidence). Confidence is independent of severity.
- **Evidence:** Short verbatim excerpt from the submitted source code. Findings with missing or fabricated evidence are discarded automatically.
- **Categories:** `bug`, `security`, `performance`, `code_quality`.
- **`overall_status`:** `needs_attention` when one or more accepted findings exist, or `passed` when `findings` is empty.
- **Errors:** `400` empty/invalid input, `413` oversized source code (`> 100 KB` default), `422` missing required fields, `429` Gemini rate limit/quota, `502` malformed AI response/network failure, `503` missing API key or unavailable model, `504` timeout.

### `POST /api/review/repository`
Discover eligible source files in a public GitHub repository, analyze them using Bandit + Semgrep + Gemini, and return an aggregated report.

**Request body:**
```json
{
  "url": "https://github.com/pallets/flask",
  "branch": "main",
  "max_files": 10
}
```

Returns `repository`, `branch`, `overall_status` (`passed`, `needs_attention`, or `partial`), `summary`, `total_discovered_files`, `total_analyzed_files`, `total_findings`, `severity_counts`, `category_counts`, `findings`, `findings_by_file`, `skipped_files` (with reasons), `warnings`, and aggregated `static_analysis` summary.

---

## Gemini API Configuration (`backend/.env`)

1. Create a Gemini API key in **Google AI Studio** (`https://aistudio.google.com/`).
2. Copy `backend/.env.example` to `backend/.env` (if not already present).
3. Configure the variables locally in `backend/.env`:
   ```env
   GEMINI_API_KEY=your_gemini_api_key_here
   GEMINI_MODEL=gemini-2.5-flash
   AI_REQUEST_TIMEOUT=30.0
   AI_MAX_SOURCE_BYTES=102400
   ```
4. Never commit `backend/.env` or expose `GEMINI_API_KEY` to the frontend.

---

## Example Public Repositories to Test

- `https://github.com/pallets/flask`
- `https://github.com/fastapi/fastapi`
- `https://github.com/vitejs/vite`

---

## Production Startup & Deployment Notes

For the complete provider-neutral production deployment checklist (environment validation, GitHub OAuth app setup, Redis/TLS, multi-worker rules, HTTPS/cookie requirements, smoke tests, and troubleshooting), see **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

**Backend (do NOT use `--reload` in production):**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2
```

**Frontend (build static bundle pointing at your deployed API):**
```powershell
cd frontend
$env:VITE_API_BASE_URL="https://your-api-domain.example.com"
npm run build
```

Serve `frontend/dist` via a static host or reverse proxy (Nginx, Caddy, Vercel, Netlify, etc.), and configure `BACKEND_CORS_ORIGINS` on the backend to include only your deployed frontend origin.

### Shared SecurityStore (Redis vs. In-Memory)

- **Development default:** When `REDIS_URL` is unset and `ENVIRONMENT=development`, the backend uses `InMemorySecurityStore` (single-process only; no Redis server required for local development or ordinary unit tests).
- **Multi-worker production requirement:** Multi-worker production deployments **must** configure `REDIS_URL` (supporting `redis://` and TLS `rediss://`) or inject another shared `SecurityStore` so OAuth states, sessions, rate limits, daily quotas, concurrency leases, and the global Gemini daily budget are enforced consistently across all workers. An in-memory store is **not** distributed.
- **Single-worker exception:** `ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=true` opts into `InMemorySecurityStore` strictly for an intentional single-worker deployment. It does **not** detect or enforce worker count and is unsafe with `--workers > 1`.
- **Fail-safe Redis behavior:** If `REDIS_URL` is configured, the backend validates the URL, opens a connection pool on startup, verifies connectivity with `PING` in FastAPI's lifespan handler, and closes the pool on shutdown. It **never** silently falls back to `InMemorySecurityStore` when Redis is unreachable or misconfigured.
- **Readiness vs. liveness:** `GET /api/health` checks basic process liveness; `GET /api/ready` verifies `SecurityStore` readiness (calling Redis `PING` when Redis is configured) and returns HTTP `503` without exposing credentials or host secrets when unavailable.

**Redis environment variables (`backend/.env`):**
```dotenv
REDIS_URL=redis://127.0.0.1:6379/0
REDIS_KEY_PREFIX=pr_sentinel
REDIS_SOCKET_TIMEOUT=2.0
REDIS_CONNECT_TIMEOUT=2.0
REDIS_MAX_CONNECTIONS=20
ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=false
```

**Local Redis startup (Docker example):**
```powershell
docker run --rm -p 6379:6379 redis:7-alpine
```

**Running Redis integration tests locally:**
```powershell
cd backend
$env:TEST_REDIS_URL="redis://127.0.0.1:6379/15"
.\.venv\Scripts\python.exe -m unittest tests.test_redis_security_store -v
```
When no Redis server is reachable at `TEST_REDIS_URL`, integration tests are explicitly skipped while unit/contract tests still run. GitHub Actions CI starts a disposable `redis:7-alpine` service container and runs all Redis integration tests automatically.

### Deployment Security Notes
- Use HTTPS in production so `SESSION_COOKIE_SECURE=true` protects OAuth correlation and session cookies.
- All workers must share the same `REDIS_URL` and `REDIS_KEY_PREFIX`.
- Note: `RedisSecurityStore` uses multi-key Lua scripts for Gemini budget reservations and is designed for a single Redis primary / managed primary endpoint (it does not claim Redis Cluster hash-slot compatibility).
- Repository review runs synchronously within bounded per-request limits (`REPO_REVIEW_MAX_FILES=10`, `REPO_REVIEW_MAX_FILE_BYTES=65536`, `REPO_REVIEW_MAX_TOTAL_BYTES=262144`) without a persistent database or background job queue.

---

## Security & Known Limitations

- **Untrusted content:** Repository files are never executed and never rendered as raw HTML.
- **Unauthenticated rate limits:** Public GitHub REST API requests are subject to GitHub's unauthenticated rate limit (typically 60 requests/hour per IP). You can optionally set `GITHUB_TOKEN` in `backend/.env` locally if you need higher limits; it is never sent to the frontend or logged.
- **Public repositories only:** Private repositories and GitHub OAuth are not implemented in Phase 2.
- **File preview limits:** Files larger than 256 KB (configurable via `GITHUB_MAX_FILE_BYTES`) or containing binary/non-UTF-8 bytes cannot be previewed.
- **Very large repositories:** GitHub may truncate recursive trees; the UI displays a warning when `truncated` or `limit_reached` is true.
- **AI analysis accuracy:** AI-powered static review highlights *potential* issues and does **not** guarantee vulnerability detection or eliminate false positives or false negatives. Prompt-injection defenses reduce risk but cannot guarantee complete immunity against every adversarial prompt.
- **Static analysis limitations:** Bandit targets Python security checks only; bundled Semgrep rules cover a focused initial set of patterns (Python, JavaScript, TypeScript, Java, C, C++). A clean scan does **not** prove the submitted code is secure.
- **Repository review bounds:** Phase 3.5 analyzes a bounded subset of eligible source files per request (`REPO_REVIEW_MAX_FILES=10`, `REPO_REVIEW_MAX_FILE_BYTES=65536`, `REPO_REVIEW_MAX_TOTAL_BYTES=262144`) using a synchronous bounded request-response workflow without persistent background jobs. Large repositories may report skipped files or truncated trees.
