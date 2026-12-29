<div align="center">

# BuildWise AI

**Geo-Based Intelligent Site Feasibility & Architectural Planning**

[![License: MIT](https://img.shields.io/badge/License-MIT-17191D.svg)](LICENSE)
[![Frontend: React 19](https://img.shields.io/badge/Frontend-React%2019%20%2B%20MapLibre-2257D6.svg)](frontend/)
[![Backend: FastAPI](https://img.shields.io/badge/Backend-FastAPI%20%2B%20Pydantic%20v2-2A7B52.svg)](backend/)
[![APIs: Zero Paid](https://img.shields.io/badge/Infrastructure-Open%20Data%20%26%20Zero%20Paid%20APIs-17191D.svg)](docs/map-and-data.md)

Turn a single map pin, street address, WGS84 coordinate pair, or traced plot boundary into a code-grounded civil engineering feasibility study, a validated multi-storey floorplan, and a print-grade vector PDF dossier — powered entirely by open geospatial data and deterministic engineering logic.

<br />

<img src="assets/brand/BuildWise_AI_intro_Gif.gif" alt="BuildWise AI Demo" width="480" />

</div>

---

## Overview

BuildWise AI pairs open satellite, elevation, seismic, hydrological, and mapping infrastructure with a **deterministic civil engineering calculation core** and an **ontology-driven spatial layout solver**. Critical metrics — terrain slope, suitability scoring, IS 1893 seismic zones, CPWD cost benchmarks, and floorplan geometry — are always calculated mathematically from codified standards, never fabricated by a language model.

Optional AI reasoning (with Bring Your Own Key support) acts strictly as an analytical advisor: summarizing findings, parsing client briefs, reviewing layouts, and explaining solver warnings while leaving certified engineering numbers untouched.

---

## Key Capabilities

- **Interactive Site Capture & GIS:** Click any plot on a MapLibre GL canvas, search addresses (Nominatim/Photon), enter WGS84 coordinates, or trace custom boundary polygons. Switch seamlessly between **Standard** vector maps (OpenFreeMap), **Satellite** hybrid (Esri World Imagery), and 3D **Terrain** relief (OpenTopoMap + AWS Terrarium DEM).
- **Deterministic Civil Engineering Core:** Evaluates 5-factor MCDA suitability (Slope, Flood, Road Access, Environmental Comfort, Facility Proximity), BIS IS 1893:2016 seismic zoning, USGS 50-year seismicity, Open-Meteo GloFAS river discharge, ECMWF ERA5 storm exposure, CPWD cost benchmarks, indicative circle-rate land valuation, passive solar/wind orientation, and 9-zone Vastu Shastra advisory.
- **Sentinel-2 Ecological Screening:** Queries ESA Copernicus Sentinel-2 L2A multispectral imagery for NDVI/NDWI/NDBI land-cover analysis, water-body detection, and tree-canopy preservation planning (with optional CPU SegFormer-B0 segmentation).
- **Ontology-Driven Blueprint Engine:** `SoleGeometryEngine` generates deterministic multi-storey plans across **T1–T4 typologies** using 60 codified space types, NBC 2016 setbacks, vertical core stacking, furniture/ventilation verification, land economics audits, ranked scheme alternatives, and an **L1–L16 validation gate** producing honest `CERTIFIED`, `NOT-CERTIFIED-FAIL-STAMP`, or `DECLINED` verdicts.
- **Measured Remediation & Version History:** Re-solves validated remediation options against real engine physics, executes approved changes transactionally, and stores immutable blueprint version snapshots with restore-by-append history inside saved user studies.
- **Hybrid AI & Encrypted BYOK:** Operates out of the box with zero API keys via the built-in deterministic engine. Authenticated users can also connect personal keys for **Groq**, **Google Gemini**, **OpenAI**, **Anthropic**, or self-hosted **Ollama**, encrypted at rest with AES-256-GCM.
- **Print-Grade Vector PDF Dossiers:** Compiles structured ReportLab PDF reports with executive scorecards, warning and certificate ledgers, room schedules, and scaled vector architectural drawings.

---

## System Architecture

```text
React 19 + Vite 8 + TypeScript 6 + MapLibre GL 6
  ├── Landing & Auth Routes (/, /sign-in, /sign-up, /verify-email, /forgot-password, /reset-password)
  └── Protected Workspace (/app)
        ├── Plot Capture, Boundary Tracing & Hybrid Basemaps
        ├── ReportSheet Dossier (Overview · Hazards · Ecology · Cost & Plan)
        └── Interactive BlueprintViewer, SchemePicker & PlanAdvisor
                │
                ▼  REST / JSON + HTTP-Only Session Cookies
FastAPI Backend (Pydantic v2)
  ├── Gateway Layer (CORS, CSRF Origin Guard, Security Headers, Rate Limits)
  ├── Auth & BYOK (/api/auth/*, /api/ai/* — AES-256-GCM encrypted credentials)
  ├── Dual-Dialect Persistence (SQLite locally · RLS-hardened PostgreSQL/Supabase in prod)
  ├── 8-Upstream Telemetry (Nominatim, Overpass, Open-Meteo, USGS, GloFAS, ERA5, Sentinel-2)
  ├── Deterministic Civil Core (MCDA, IS 1893, CPWD, Orientation, Land Value, Vastu)
  ├── SoleGeometryEngine (T1–T4 · 60 Space Types · L1–L16 Gate · Remediation)
  ├── ExecutionResolver (Deterministic Engine · Groq · Gemini · OpenAI · Anthropic · Ollama)
  └── ReportLab Vector PDF Compiler
```

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 19, TypeScript 6, Vite 8, Tailwind CSS 3 (`@tailwindcss/container-queries`), MapLibre GL 6, Framer Motion, Lenis, Better Auth client |
| **Backend** | FastAPI, Pydantic v2, Uvicorn, httpx, Shapely, NumPy, ReportLab, cryptography, psycopg 3 |
| **Database** | SQLite (`backend/data/buildwise.db`) for local setup; PostgreSQL (Supabase) in production |
| **Geospatial & Data** | OpenFreeMap, OpenStreetMap (Nominatim / Overpass), Photon, Esri World Imagery, OpenTopoMap, AWS Terrarium DEM, Open-Meteo (Elevation, Forecast, ERA5, GloFAS), USGS FDSN, Copernicus Sentinel-2 L2A |
| **AI Providers** | Built-in Deterministic Engine (default), Groq, Google Gemini, OpenAI, Anthropic, Ollama |
| **Hosting & Delivery** | Vercel (frontend), Render (backend), Supabase (PostgreSQL), Brevo (transactional OTP email) |

---

## Quick Start

### Windows (One-Click Setup & Launch)

```bat
.\run_project.bat
```

Automatically creates `backend\venv`, installs backend and frontend dependencies, initializes local `.env` files with unique local secrets, and starts both servers. Run `.\run_project.bat --install` to force reinstallation.

### Manual Local Setup

#### 1. Backend

```bash
cd backend
python -m venv venv
# Windows (PowerShell): .\venv\Scripts\Activate.ps1
# Linux / macOS:        source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Backend endpoints: `http://localhost:8000/docs` (OpenAPI) · `http://localhost:8000/api/health`

#### 2. Frontend

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open **`http://localhost:5173`** in your browser.

---

## Local Environment Setup

Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env`. No external database server or paid API key is required for local runs — SQLite initializes automatically on startup.

| File | Variable | Default | Local Usage |
| :--- | :--- | :--- | :--- |
| `frontend/.env` | `VITE_API_URL` | `http://localhost:8000` | Points the frontend to your local backend API. |
| `backend/.env` | `DEFAULT_AI_PROVIDER` | `mock` | Keep `mock` to run completely free with the built-in deterministic engine. |
| `backend/.env` | `ENABLE_DEV_OTP_BYPASS` | `false` | Optional local-only flag: set `true` to verify sign-ups using OTP `123456` without configuring an email provider (ignored in production). |

For the complete configuration reference, optional AI provider keys, and production overrides, see [Getting Started](docs/getting-started.md) and [Deployment](docs/deployment.md).

---

## Documentation

| Guide | Description |
| :--- | :--- |
| [Getting Started](docs/getting-started.md) | Prerequisites, full `.env` reference, first-analysis walkthrough, and troubleshooting. |
| [Architecture](docs/architecture.md) | System diagram, `/api/analyze` lifecycle, database schema, and module inventory. |
| [Frontend](docs/frontend.md) | Design system tokens, routing, component catalog, `ReportSheet` tabs, and MapLibre layers. |
| [Backend API](docs/backend-api.md) | Complete REST API reference, auth/BYOK/versioning routes, middleware, and rate limits. |
| [AI Pipeline](docs/ai-pipeline.md) | `ExecutionResolver`, provider adapters, prompt boundaries, sanitizers, and layout advisors. |
| [Blueprint Engine](docs/blueprint-engine.md) | Typology dispatch (T1–T4), invariants, land economics, L1–L16 gate, and PDF drawings. |
| [Space Engine](docs/space-engine.md) | Deterministic solver internals, escalation ladder, invariant sweep, and certification model. |
| [Map & Data Providers](docs/map-and-data.md) | Basemap modes, telemetry pipelines, and open-data attribution obligations. |
| [Testing & QA](docs/testing.md) | Automated verification suites, contract gates, and browser audits. |
| [Deployment](docs/deployment.md) | Production deployment on Vercel, Render, and Supabase, security controls, and probes. |

---

## License

Released under the [MIT License](LICENSE). Copyright &copy; 2026 Rolan Lobo.

Third-party map tiles, elevation grids, meteorological datasets, seismic catalogs, and satellite imagery remain governed by their respective open licenses. See [Map & Data Providers](docs/map-and-data.md) for full attribution notices.
