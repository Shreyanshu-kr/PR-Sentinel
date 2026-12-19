# PR Sentinel

**AI-Powered Code Review & Repository Intelligence Platform**

> Current stage: **Initial Project Setup** (FastAPI backend + React/TypeScript/Vite/Tailwind frontend + health check).  
> AI, RAG, GitHub OAuth, and PostgreSQL integration will be added in later phases.

---

## Project Structure

```text
PR-Sentinel/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py              # FastAPI app entry point, CORS, routes
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   └── config.py        # Settings loaded from environment variables
│   │   └── api/
│   │       ├── __init__.py
│   │       └── routes/
│   │           ├── __init__.py
│   │           └── health.py    # GET /api/health endpoint
│   ├── tests/
│   │   └── __init__.py
│   ├── .env.example             # Sample backend environment variables
│   └── requirements.txt         # Python dependencies
├── frontend/
│   ├── index.html               # HTML shell for Vite
│   ├── package.json             # Frontend dependencies & scripts
│   ├── tsconfig.json            # Root TypeScript config (project references)
│   ├── tsconfig.app.json        # TypeScript config for src/
│   ├── tsconfig.node.json       # TypeScript config for vite.config.ts
│   ├── vite.config.ts           # Vite + React + Tailwind + /api proxy
│   ├── .env.example             # Sample frontend environment variables
│   └── src/
│       ├── main.tsx             # React entry point
│       ├── index.css            # Tailwind CSS import
│       ├── App.tsx              # Health-check UI connected to backend
│       └── vite-env.d.ts        # Vite TypeScript client types
├── .gitignore
└── README.md
```

---

## Prerequisites (Windows 11)

- **Python 3.11+** (verified with `python --version`)
- **Node.js 20+** and **npm** (verified with `node --version` and `npm --version`)

---

## Setup & Run (Windows PowerShell)

Open **two** PowerShell terminals in the `PR-Sentinel` root directory: one for the backend and one for the frontend.

### 1. Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

> If PowerShell blocks `Activate.ps1`, run once for your current user:
> ```powershell
> Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
> ```

Backend URLs:
- API Root: `http://127.0.0.1:8000/`
- Health Check: `http://127.0.0.1:8000/api/health`
- Interactive Docs (Swagger UI): `http://127.0.0.1:8000/docs`

### 2. Frontend (React + TypeScript + Vite + Tailwind CSS)

```powershell
cd frontend
npm install
npm run dev
```

Frontend URL:
- App: `http://localhost:5173`

> Note: In local development, Vite proxies `/api/*` requests to `http://127.0.0.1:8000` (configured in `frontend/vite.config.ts`).  
> You can optionally copy `frontend\.env.example` to `frontend\.env` to set `VITE_API_BASE_URL` directly.

---

## Build Frontend for Production

```powershell
cd frontend
npm run build
npm run preview
```

---

## Security Notes

- Never commit `.env` files, API keys, or secrets.
- Only `.env.example` templates are tracked in git.
- Keep `BACKEND_CORS_ORIGINS` restricted to trusted origins.
