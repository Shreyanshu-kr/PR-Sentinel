# PR Sentinel

**AI-Powered Code Review & Repository Intelligence Platform**

> Current stage: **Phase 2 — GitHub Repository Integration**  
> Analyze any public GitHub repository, inspect its metadata, browse its directory/file tree, and safely read source files.  
> AI code review, RAG, GitHub OAuth, and PostgreSQL will be added in later phases.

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

---

## Project Architecture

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
│   │   │   └── github.py            # Pydantic response models
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   └── github_service.py    # URL/path validation + GitHub REST API client
│   │   └── api/
│   │       ├── __init__.py
│   │       └── routes/
│   │           ├── __init__.py
│   │           ├── health.py        # GET /api/health
│   │           └── github.py        # /api/github/* endpoints
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── test_health.py           # Phase 1 health-check tests
│   │   └── test_github.py           # Phase 2 mocked GitHub integration tests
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
│       │   └── github.ts            # TypeScript API types
│       ├── services/
│       │   └── githubApi.ts         # Centralized HTTP API client
│       ├── components/
│       │   └── github/
│       │       ├── RepositoryInput.tsx
│       │       ├── RepositoryOverview.tsx
│       │       ├── RepositoryExplorer.tsx
│       │       └── CodeViewer.tsx
│       └── App.tsx                  # Dashboard layout & state management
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

---

## Example Public Repositories to Test

- `https://github.com/pallets/flask`
- `https://github.com/fastapi/fastapi`
- `https://github.com/vitejs/vite`

---

## Security & Known Limitations

- **Untrusted content:** Repository files are never executed and never rendered as raw HTML.
- **Unauthenticated rate limits:** Public GitHub REST API requests are subject to GitHub's unauthenticated rate limit (typically 60 requests/hour per IP). You can optionally set `GITHUB_TOKEN` in `backend/.env` locally if you need higher limits; it is never sent to the frontend or logged.
- **Public repositories only:** Private repositories and GitHub OAuth are not implemented in Phase 2.
- **File preview limits:** Files larger than 256 KB (configurable via `GITHUB_MAX_FILE_BYTES`) or containing binary/non-UTF-8 bytes cannot be previewed.
- **Very large repositories:** GitHub may truncate recursive trees; the UI displays a warning when `truncated` or `limit_reached` is true.
