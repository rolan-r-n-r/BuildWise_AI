# Getting Started with BuildWise AI

Onboarding guide covering prerequisites, local installation, environment configuration, first analysis walkthrough, and troubleshooting.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Installation & Quick Start](#installation--quick-start)
- [Environment Configuration](#environment-configuration)
- [First Analysis Walkthrough](#first-analysis-walkthrough)
- [Troubleshooting](#troubleshooting)
- [Next Steps](#next-steps)

---

## Prerequisites

| Tool | Minimum Version | Recommended Version | Verification Command |
| :--- | :--- | :--- | :--- |
| **Python** | 3.10+ | 3.12 (matches CI) | `python --version` |
| **Node.js** | 18.0+ | 22.x LTS (matches CI) | `node --version` |
| **npm** | 9.0+ | 10.x+ | `npm --version` |
| **Git** | 2.30+ | Latest | `git --version` |

> [!NOTE]
> No external database server is required for local development. BuildWise initializes a local SQLite database at `backend/data/buildwise.db` automatically on startup. Production deployments use PostgreSQL (e.g., Supabase) via `DATABASE_URL`.

---

## Installation & Quick Start

### One-Click Windows Launcher

```bat
.\run_project.bat
```

On first run, `run_project.bat`:
1. Creates a Python virtual environment at `backend\venv` and installs `backend/requirements.txt`.
2. Creates `backend\.env` from `backend/.env.example` with fresh random local values for `BETTER_AUTH_SECRET` and `AI_CREDENTIAL_ENCRYPTION_KEY`.
3. Installs npm dependencies in `frontend/node_modules` and copies `frontend/.env.example` to `frontend/.env`.
4. Frees stale processes listening on ports `8000` and `5173`.
5. Starts the backend via `python run_backend.py` and the frontend via `npm run dev`.

Subsequent runs skip installation. Pass `--install`, `--setup`, or `-s` to force reinstallation.

### Manual Backend Setup

```bash
cd backend

# Create and activate virtual environment (matches run_project.bat & .gitignore)
python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env

# Option A: run via launcher script (reads HOST, PORT, and reload setting from .env)
python run_backend.py

# Option B: run via uvicorn directly
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify the backend:
- Interactive OpenAPI docs: `http://localhost:8000/docs`
- Liveness probe: `http://localhost:8000/api/health`
- Readiness probe (checks DB connectivity): `http://localhost:8000/api/ready`

> [!TIP]
> `backend/requirements.txt` includes the spectral-index imagery packages (`scipy`, `rasterio`). Optional SegFormer CPU segmentation packages (`torch`, `transformers`) live in `backend/requirements-vision.txt`, and test dependencies (`pytest`, `pytest-asyncio`, `pypdf`) live in `backend/requirements-dev.txt`. Keep `ENABLE_SEGFORMER=false` (the default) on memory-constrained hosts.

### Manual Frontend Setup

In a second terminal:

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open `http://localhost:5173`.

---

## Environment Configuration

### Backend (`backend/.env`)

Reference values from `backend/.env.example` and `backend/app/config.py`:

| Variable | Required | Default (`config.py`) | Description |
| :--- | :---: | :--- | :--- |
| `ENVIRONMENT` | No | `development` | `development` or `production` (also checks `ENV`). |
| `HOST` | No | `127.0.0.1` (`0.0.0.0` in prod/Render) | Bind interface for `run_backend.py`. |
| `PORT` | No | `8000` | HTTP port. |
| `CORS_ORIGINS` | Prod | `http://localhost:5173,http://127.0.0.1:5173,https://buildwise-studio.vercel.app,https://buildwise.vercel.app` (`.env.example` sets localhost-only) | Allowed browser origins. Accepts comma-separated values or a JSON array. |
| `CORS_ORIGIN_REGEX` | No | `^https://(buildwise-studio[a-zA-Z0-9-]*\|buildwise[a-zA-Z0-9-]*)\.vercel\.app$` | Optional regex for preview deployments. |
| `COOKIE_SAMESITE` | Prod | `lax` (`none` in prod) | Session cookie `SameSite` policy. Use `none` for cross-site HTTPS (Vercel → Render). |
| `COOKIE_SECURE` | Prod | `false` (`true` in prod) | Set `true` in production HTTPS environments. |
| `TRUSTED_PROXIES` | No | `127.0.0.1,::1,testclient,localhost` | Direct peers trusted to supply `X-Forwarded-For` for rate limiting. |
| `DATABASE_URL` | Prod | *(empty)* | PostgreSQL connection URL (`postgres://` or `postgresql://`). Empty uses SQLite. |
| `DATABASE_PATH` | No | `data/buildwise.db` (relative to `backend/`) | SQLite file path when `DATABASE_URL` is unset. |
| `BETTER_AUTH_SECRET` | **Prod** | dev placeholder | 32+ character signing secret. Must be replaced in production. |
| `BETTER_AUTH_URL` | Prod | `http://localhost:5173` | Frontend origin used in CSRF trusted-origin checks. |
| `AI_CREDENTIAL_ENCRYPTION_KEY` | **Prod** | dev placeholder | 32+ character secret used to derive the AES-256-GCM key for stored BYOK credentials. |
| `DEFAULT_AI_PROVIDER` | No | `mock` | Server default: `mock`, `groq`, `gemini`, `openai`, `anthropic`, or `ollama`. |
| `BREVO_API_KEY` | Prod | *(empty)* | Brevo v3 API key for email verification and password reset OTP delivery. |
| `BREVO_SENDER_EMAIL` | Prod | `security@buildwise.ai` | Verified sender email address in Brevo. |
| `BREVO_SENDER_NAME` | No | `BuildWise AI` | Sender display name for OTP emails. |
| `ENABLE_DEV_OTP_BYPASS` | No | `false` | Local-only opt-in allowing OTP `123456` when `ENVIRONMENT != production` and `BREVO_API_KEY` is unset. Ignored in production. |
| `GROQ_API_KEY` | No | *(empty)* | Optional dev/server-side key for Groq Cloud. |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b` (`llama-3.3-70b-versatile` in `.env.example`) | Default Groq model override. |
| `GROQ_ADVISOR_MODEL` | No | *(empty)* | Optional Groq model override used specifically by `backend/app/ai/floorplan_advisor.py`. |
| `GEMINI_API_KEY` | No | *(empty)* | Optional dev/server-side key for Google Gemini. |
| `OLLAMA_BASE_URL` | No | `http://localhost:11434` | Default Ollama host URL when `ollama` is selected. |
| `ENABLE_SEGFORMER` | No | `false` | Enables CPU SegFormer-B0 segmentation in `/api/site-vision`. Keep `false` on 512 MB hosts. |

> [!TIP]
> **Zero-Key Mode & BYOK:** Leaving `GROQ_API_KEY` and `GEMINI_API_KEY` empty runs BuildWise with the built-in deterministic engine (`DEFAULT_AI_PROVIDER=mock`). Signed-in users can configure personal API keys for **Groq**, **Google Gemini**, **OpenAI**, **Anthropic**, or **Ollama** under **Settings → AI Provider**; keys are encrypted at rest with AES-256-GCM. Never commit `.env` files or secrets to Git.

### Frontend (`frontend/.env`)

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `VITE_API_URL` | No | `http://localhost:8000` | Backend API base URL (no trailing slash). |
| `VITE_WAKEUP_URL` | No | *(empty)* | Optional custom wake-up probe URL; defaults to `${VITE_API_URL}/api/wake-up`. |
| `VITE_PREVIEW_PROTOTYPES` | No | *(unset)* | Set to `1` to enable the `/preview` trace prototype route outside `vite dev`. |

---

## First Analysis Walkthrough

1. **Open BuildWise:** Visit `http://localhost:5173`. The marketing landing page loads at `/`.
2. **Create an Account & Verify Email:** Navigate to `/sign-up`, register, and verify your email with the 6-digit OTP at `/verify-email`.
   - For local testing without Brevo, set `ENABLE_DEV_OTP_BYPASS=true` in `backend/.env` (with `ENVIRONMENT=development` and empty `BREVO_API_KEY`) and enter `123456`.
3. **Enter the Workspace (`/app`):** After verification, `/app` opens the MapLibre workspace.
4. **Select or Trace a Site:** Click the map, search an address, enter WGS84 coordinates, or trace a plot boundary polygon.
5. **Configure Project Parameters:** Set built-up area (500–50,000 sq ft), building typology (`residential_single`, `residential_multi`, `commercial`, `industrial`), storeys (1–4), quality grade (`basic`, `standard`, `premium`), ground coverage ratio (0.40–0.75), and optional client notes.
6. **Run Analysis:** Submit to execute `POST /api/analyze`. Suitability scoring, IS 1893 seismic zoning, flood discharge, CPWD costs, orientation, land value, Vastu advisory, and engineering recommendations appear in the HUD and ReportSheet drawer (`Overview`, `Hazards`, `Ecology`, `Cost & Plan`).
7. **Generate Blueprint & Remediate:** Open **Cost & Plan → Blueprint** to generate a deterministic multi-floor layout with its L1–L16 validation gate, certificate, ranked scheme alternatives, and measured remediation options.
8. **Save & Export:** Save the study to your account (with immutable blueprint version history) and export the ReportLab vector PDF dossier.

---

## Troubleshooting

| Symptom | Likely Cause | Fix |
| :--- | :--- | :--- |
| `ERR_CONNECTION_REFUSED` on `:8000` | Backend not running or failed to boot. | Activate `backend\venv` and run `uvicorn app.main:app --reload`; inspect startup logs. |
| `429 Rate limit exceeded` | Request budget hit (`30/min` core analysis, `60/min` map proxies, `45/min` wake-up, `20/min` AI config, or auth endpoint limiters). | Wait up to 60 seconds for the sliding window to reset. |
| `403 CSRF validation failed` | Mutating request with a session cookie came from an unlisted `Origin` or `Referer`. | Confirm `CORS_ORIGINS` and `BETTER_AUTH_URL` match your frontend URL exactly. |
| OTP emails do not arrive locally | `BREVO_API_KEY` is unset in local development. | Configure Brevo credentials, or set `ENABLE_DEV_OTP_BYPASS=true` locally (never in production) and use OTP `123456`. |
| Map tiles render blank | Firewall or CDN issue on OpenFreeMap. | Wait for the automatic OSM/Carto raster fallback, or switch to **Satellite** / **Terrain** in `MapStyleSelector`. |
| `503` on `/api/ready` | Database file path unwritable or PostgreSQL `DATABASE_URL` unreachable. | Check `DATABASE_PATH` permissions locally or `DATABASE_URL` / SSL settings in production. |
| PDF generation fails | ReportLab or font loading error (`backend/app/assets/fonts/`). | Run `python -m pytest tests/reports/test_pdf_report_v9.py` from `backend/`. |
| Frontend TypeScript build errors | Type mismatch or stale `node_modules`. | Run `npm run build` in `frontend/` to inspect exact `tsc -b` diagnostics. |

---

## Next Steps

- [System Architecture](architecture.md)
- [Frontend Architecture & Design System](frontend.md)
- [Backend API Reference](backend-api.md)

---

[Next: System Architecture →](architecture.md)
