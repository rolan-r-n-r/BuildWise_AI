# System Architecture

High-level architecture, request lifecycle, persistence model, and module inventory across BuildWise AI.

## Table of Contents

- [System Overview](#system-overview)
- [Architecture Diagram](#architecture-diagram)
- [Request Lifecycle of `/api/analyze`](#request-lifecycle-of-apianalyze)
- [Database & Persistence Model](#database--persistence-model)
- [Module Map](#module-map)
- [Decoupled AI Adapter Architecture](#decoupled-ai-adapter-architecture)
- [Next Steps](#next-steps)

---

## System Overview

BuildWise AI is a two-tier web application:

1. **Frontend Tier (`frontend/`):** React 19, TypeScript 6, Vite 8, Tailwind CSS 3 (`@tailwindcss/container-queries`), and MapLibre GL 6. Serves a code-split marketing landing page (`/`), authentication routes (`/sign-in`, `/sign-up`, `/verify-email`, `/forgot-password`, `/reset-password`), and the protected geospatial engineering workspace (`/app`).
2. **Backend Tier (`backend/`):** FastAPI with Pydantic v2. Houses authentication (`/api/auth/*`), BYOK credential management (`/api/ai/*`), project and immutable blueprint-version persistence (SQLite locally, PostgreSQL/Supabase in production), concurrent external geospatial telemetry ingestion, the deterministic civil calculation core, the ontology-driven spatial engine (`SoleGeometryEngine`), transactional remediation, hybrid AI orchestration (`ExecutionResolver`), and ReportLab vector PDF compilation.

---

## Architecture Diagram

```mermaid
graph TD
    subgraph Browser ["Frontend Tier (React 19 + Vite 8 + MapLibre GL 6)"]
        Landing["LandingPage (/)"]
        AuthUI["Auth Pages (/sign-in, /sign-up, /verify-email)"]
        MapUI["MapCanvas + TraceToolbar + CaptureSheet"]
        HUD["AnalysisHUD + AnalysisForm"]
        RS["ReportSheet (Overview / Hazards / Ecology / Cost & Plan)"]
        BV["BlueprintViewer + SchemePicker + PlanAdvisorPanel"]
    end

    subgraph Gateway ["FastAPI Gateway (backend/app/main.py)"]
        MW["CORS + CSRF Origin + Security Headers + 10 MB Limit + Rate Limiters"]
        AuthRouter["/api/auth/* (Better Auth Compatible + Brevo OTP)"]
        AIRouter["/api/ai/* (BYOK Credential Store)"]
        CoreAPI["Core REST Controllers (/api/analyze, /api/generate-floorplan, /api/report, /api/projects)"]
    end

    subgraph Persistence ["Dual-Dialect DB (SQLite / PostgreSQL)"]
        DB[("user, session, account, verification\nprojects, blueprint_versions\nrecommendation_executions\nuser_ai_credentials, user_ai_preferences")]
    end

    subgraph External ["External Geospatial & Climate APIs"]
        Geo["Nominatim / Photon Geocoding"]
        Overpass["Overpass API (Nearest Road & Amenities)"]
        DEM["Open-Meteo Elevation (5-pt DEM)"]
        Climate["Open-Meteo Forecast & ERA5"]
        USGS["USGS FDSN Earthquake Catalog"]
        GloFAS["Open-Meteo GloFAS River Discharge"]
        S2["Copernicus Sentinel-2 L2A (STAC/COG)"]
    end

    subgraph CivilCore ["Deterministic Engineering Core"]
        MCDA["suitability_service.py (5-Factor MCDA)"]
        Orient["orientation_service.py"]
        Cost["cost_service.py (CPWD)"]
        Hazard["hazard_service.py (IS 1893, GloFAS, ERA5)"]
        LandVal["landvalue_service.py"]
        Vastu["vastu_service.py"]
        Recs["recommendation_service.py"]
        Vision["vision/ (NDVI, NDWI, NDBI, opt. SegFormer)"]
    end

    subgraph BlueprintCore ["Spatial Engine & Remediation"]
        Engine["floorplan/engine.py (SoleGeometryEngine, T1-T4)"]
        Ontology["floorplan/ontology.py (60 Space Types)"]
        Gate["floorplan/validation_gate.py (L1-L16)"]
        Schemes["floorplan/scheme_solver.py"]
        Rem["floorplan/remediation.py (Dry-Run & Transactional Execute)"]
    end

    subgraph AIAndPDF ["Hybrid AI & Document Pipeline"]
        Resolver["ai/execution_resolver.py (BYOK + Deterministic)"]
        Sanitizer["services/ai_narrative.py (Numeric Redaction)"]
        PDF["services/report_service.py (ReportLab Vector PDF)"]
    end

    AuthUI --> MW --> AuthRouter --> DB
    MapUI --> MW --> CoreAPI
    HUD --> MW
    RS --> MW
    BV --> MW
    MW --> AIRouter --> DB

    CoreAPI --> DB
    CoreAPI --> Geo
    CoreAPI --> Overpass
    CoreAPI --> DEM
    CoreAPI --> Climate
    CoreAPI --> USGS
    CoreAPI --> GloFAS
    CoreAPI --> S2

    Geo --> CivilCore
    Overpass --> CivilCore
    DEM --> CivilCore
    Climate --> CivilCore
    USGS --> CivilCore
    GloFAS --> CivilCore
    S2 --> Vision

    CoreAPI --> Engine
    Engine --> Ontology
    Engine --> Gate
    Engine --> Schemes
    CoreAPI --> Rem --> DB

    CivilCore --> Resolver --> Sanitizer
    Engine --> PDF
    Sanitizer --> PDF
```

---

## Request Lifecycle of `/api/analyze`

1. **Middleware & Rate Limit Gate:** Enforces 10 MB body limit, security headers, CSRF origin check (when session cookie is present), and sliding-window rate limit (`30 req / 60s` per trusted client IP).
2. **Boundary Validation:** If a traced `boundary` polygon is provided, `boundary_service.summarize_boundary()` recomputes authoritative shoelace area and perimeter and warns if client area differs by more than 1%.
3. **Concurrent Telemetry Fetch:** Launches **8 independent upstream tasks concurrently** at `t = 0`:
   - Reverse geocoding (`Nominatim`)
   - 5-point DEM elevation & slope (`Open-Meteo Elevation`)
   - Microclimate & rainfall (`Open-Meteo Forecast` / `ERA5`)
   - Nearest road (`Overpass API`)
   - Nearby amenities within 1.5 km (`Overpass API`)
   - Historical earthquakes within 250 km / 50 yr (`USGS FDSN`)
   - River discharge ratio (`Open-Meteo GloFAS`)
   - Extreme wind/rainfall (`ECMWF ERA5`)
   - Each upstream records fetch provenance (`data_sources`) and degrades gracefully with explicit `warnings` and `degraded_mode = true` if unreachable.
4. **Deterministic Engineering Core:**
   - **Hazard Profile** (`hazard_service.py`): IS 1893:2016 zone, flood pressure, storm exposure.
   - **MCDA Suitability** (`suitability_service.py`): **Slope 25% · Flood Risk 20% · Road Access 25% · Environmental Comfort 20% · Facility Proximity 10%**. Slope bands are single-sourced from `services/methodology.py`.
   - **Orientation** (`orientation_service.py`): Passive solar axis and prevailing wind alignment.
   - **Cost Estimation** (`cost_service.py`): CPWD rate benchmarks adjusted for slope and storeys.
   - **Site Risks** (`risk_service.py`): Categorized risks with mitigation strategies.
   - **Land Value** (`landvalue_service.py`): Circle-rate spatial matching using authoritative boundary area when present.
   - **Vastu Advisory** (`vastu_service.py`): 9-zone Mandala, slope reading from real DEM samples, and road approach ranking.
   - **Recommendations** (`recommendation_service.py`): Ranked traceable recommendations; top 8 passed to the AI narrative payload.
5. **Hybrid Narrative Synthesis:** `ExecutionResolver` chooses the user's configured BYOK provider or falls back to the built-in deterministic engine (`MockExplanationAdapter`). `services/ai_narrative.py` redacts any ungrounded numeric/score/currency/seismic claims from LLM text so certified numbers come solely from the deterministic core. Narrative output is stamped `narrative_class = "advisory_non_certified"`.
6. **Response Delivery:** Returns `AnalysisResponse` with deterministic `feasibility_score`, `cost_breakdown`, `vastu_compliance`, `methodology`, `data_sources`, `warnings`, `ai_metadata`, and optional validated `structured_narrative`.

---

## Database & Persistence Model

Implemented in `backend/app/db/database.py` with automatic schema initialization on boot (`init_db()`):

- **Local Development:** SQLite (`WAL` mode, foreign keys enabled, `busy_timeout = 5000ms`) at `backend/data/buildwise.db` (override via `DATABASE_PATH`).
- **Production:** PostgreSQL (Supabase) via `psycopg` 3 with a thread-safe connection pool (`max_size=5`, `connect_timeout=10`, SSL enforced for remote hosts) whenever `DATABASE_URL` starts with `postgres://` or `postgresql://`. A compatibility wrapper (`PgConnectionWrapper` / `PgCursorWrapper`) translates `?` placeholders and wraps rows as `PgRow`.
- **Supabase SQL migration & RLS lockdown:** Checked in at `backend/app/db/supabase_migration.sql` (matching `POSTGRES_SCHEMA_SQL` in `database.py`), with an idempotent remediation migration for existing databases at `backend/app/db/migrations/001_enable_rls_and_lockdown_public.sql`. Because BuildWise connects exclusively via FastAPI using direct `psycopg` owner/`BYPASSRLS` access (not Supabase Auth or PostgREST), all 9 `public` tables enable Row Level Security (RLS), attach `AS RESTRICTIVE` default-deny policies (`deny_anon_access`, `deny_authenticated_access`), and revoke privileges from `PUBLIC`, `anon`, and `authenticated`. `FORCE ROW LEVEL SECURITY` is intentionally omitted so backend access continues working.
- **SQLite legacy verification migration:** `init_db()` tracks `PRAGMA user_version` (`< 2`) to grandfather pre-verification accounts with `emailVerified = 1`.

| Table | Purpose |
| :--- | :--- |
| `user` | Registered user accounts (`emailVerified` enforced before login/session). |
| `session` | Active opaque session tokens with UTC expiry. |
| `account` | Credential records (scrypt password hashes). |
| `verification` | Single-use hashed 6-digit OTP records for email verification and password reset (max 5 attempts). |
| `projects` | Multi-user saved feasibility studies (unique per-user normalized `name`, parameters, boundary, analysis, floorplan, site vision). |
| `user_ai_credentials` | Per-user BYOK API keys encrypted with AES-256-GCM (`encrypted_api_key`, masked `key_hint`, `base_url`, `selected_model`, `status`). |
| `user_ai_preferences` | Per-user `preferred_provider`, `preferred_model`, and `fallback_to_deterministic`. |
| `blueprint_versions` | Immutable per-project version snapshots (`version_number`, `parent_version_id`, `change_trigger`, `plan_hash`, `verdict`, `validation_gate_status`, full JSON snapshot). |
| `recommendation_executions` | Audit trail for transactional recommendation executions (`rec_id`, `plan_hash_before`/`after`, `strategy_id`, `status`, `resulting_version_id`, duration). |

---

## Module Map

### Backend (`backend/app/`)

```text
backend/app/
├── main.py                        # FastAPI app, middleware, core/project/floorplan routes
├── config.py                      # Environment settings & production security validation
├── auth/
│   ├── routes.py                  # Better Auth-compatible auth & OTP routes
│   ├── dependencies.py            # get_current_user / get_optional_current_user + session cache
│   ├── crypto.py                  # scrypt password hashing, OTP hashing, token generation
│   ├── brevo.py                   # Brevo v3 transactional OTP email delivery
│   └── models.py                  # AuthenticatedUser model
├── db/
│   ├── database.py                # SQLite + PostgreSQL pool & schema init
│   ├── project_repository.py      # ProjectRepository & BlueprintVersionRepository
│   ├── ai_credential_repository.py# AICredentialRepository
│   ├── supabase_migration.sql     # PostgreSQL complete schema + RLS lockdown
│   └── migrations/
│       └── 001_enable_rls_and_lockdown_public.sql  # Idempotent RLS remediation
├── ai/
│   ├── __init__.py                # get_ai_adapter() factory
│   ├── routes.py                  # /api/ai/* BYOK configuration router
│   ├── execution_resolver.py      # Centralized BYOK vs deterministic execution strategy
│   ├── base_adapter.py            # Abstract explanation adapter contract
│   ├── mock_adapter.py            # Built-in deterministic commentary engine
│   ├── groq_adapter.py            # Groq Cloud adapter
│   ├── gemini_adapter.py          # Google Gemini adapter
│   ├── openai_adapter.py          # OpenAI adapter
│   ├── anthropic_adapter.py       # Anthropic Claude adapter
│   ├── ollama_adapter.py          # Ollama self-hosted adapter (SSRF-guarded)
│   ├── prompts.py                 # System & rich site-analysis prompt builders
│   ├── blueprint_program.py       # Room program synthesis with deterministic fallback
│   ├── requirements_parser.py     # Free-text client brief -> ExtractedClientConstraints
│   ├── placement_reasoner.py      # Pre-solver band/zone reasoning
│   ├── layout_critic.py           # Post-solve LLM architectural review (1h LRU cache)
│   ├── floorplan_advisor.py       # Advisory wording over measured remediation options
│   ├── errors.py                  # Provider error classification
│   └── ssrf.py                    # Outbound URL validation for custom Ollama endpoints
├── placement/
│   ├── kb.py                      # Codified architectural placement rules (NBC 2016 / Vastu)
│   └── validator.py               # Deterministic validation & auto-repair
├── schemas/                       # Pydantic v2 contracts (request, response, floorplan,
│                                  # multi_floor_plan, project, remediation, scheme,
│                                  # land_economics, space_identity, blueprint_ai,
│                                  # site_design_context, site_intelligence, site_plan,
│                                  # site_vision, room_program, typology, analysis)
├── services/
│   ├── suitability_service.py     # 5-factor MCDA scoring
│   ├── methodology.py             # Single-source slope bands & disclosure formulas
│   ├── orientation_service.py     # Solar/wind passive orientation
│   ├── cost_service.py            # CPWD cost estimation
│   ├── hazard_service.py          # IS 1893, USGS seismic, GloFAS flood, ERA5 storm
│   ├── landvalue_service.py       # Circle-rate valuation
│   ├── vastu_service.py           # 9-zone Mandala & road approach
│   ├── risk_service.py            # Site risk synthesis
│   ├── recommendation_service.py  # Traceable IS-code recommendations
│   ├── regulatory_service.py      # Statutory setback/coverage defaults
│   ├── boundary_service.py        # Authoritative shoelace boundary validation
│   ├── site_preview_service.py    # Hash-cached deterministic site preview overlay
│   ├── geocode_service.py         # Nominatim/Photon forward & reverse proxy (1 req/s throttle)
│   ├── road_service.py            # Overpass nearest-road & amenity proxy
│   ├── external_data_service.py   # Nominatim, Open-Meteo elevation & climate fetchers
│   ├── ai_crypto.py               # AES-256-GCM BYOK encryption & key masking
│   ├── ai_narrative.py            # Narrative numeric/claim sanitizer
│   ├── blueprint_ai_advisor.py    # 7-category plan warning analyzer (BYOK + deterministic)
│   ├── plan_verdict.py            # Single-source CERTIFIED / NOT-CERTIFIED / DECLINED logic
│   ├── report_service.py          # ReportLab vector PDF builder & cache
│   ├── floorplan/                 # SoleGeometryEngine, ontology (60 types), typologies (T1-T4),
│   │                              # validation_gate (L1-L16), scheme_solver, constrained_solver,
│   │                              # land_economics, identity, furniture, ventilation, remediation,
│   │                              # strategy_escalation, plausibility, wall_graph, drawing_ir,
│   │                              # svg_generator, room_aliases, area_reconciliation, proportion_law,
│   │                              # csp_engine (legacy regression tests)
│   └── vision/                    # stac_client, imagery_fetch, indices, segmentation,
│                                  # vectorize, site_vision_service
├── assets/
│   ├── brand/                     # Raster brand marks embedded in PDFs
│   └── fonts/                     # Inter TTF fonts for ReportLab subsetting
└── utils/                         # cache_utils.py, geo_utils.py
```

### Backend Scripts (`backend/scripts/`)

- `qa_gates.py`, `qa_invariant_sweep.py`, `qa_circulation_determinism.py` — automated gate runner, invariant sweep, and cross-process determinism matrix
- `space_engine_baseline.py`, `space_proportion_baseline.py` — read-only engine baseline scripts
- `capture_landing_generation.py`, `capture_warning_fixture.py` — deterministic fixture generators
- `assign_legacy_projects.py` — one-time helper for assigning legacy unowned projects

### Frontend (`frontend/src/`)

```text
frontend/src/
├── main.tsx                       # Entry point
├── RouterRoot.tsx                 # Code-split routes + SEO metadata + ProtectedApp guard
├── App.tsx                        # Main /app workspace orchestrator
├── index.css                      # Design tokens, typography, glass & responsive rules
├── config/env.ts                  # VITE_API_URL / VITE_WAKEUP_URL
├── lib/auth-client.ts             # Better Auth React client (emailOTPClient plugin)
├── auth/                          # AuthLayout, SignInPage, SignUpPage, VerifyEmailPage,
│                                  # ForgotPasswordPage, ResetPasswordPage, AccountModal
├── landing/                       # Marketing landing page (Hero, HeroModel, StandardsSection,
│                                  # FeatureStrip, ServerStatusWidget, router, interaction/)
├── design/                        # Shared tokens, breakpoints, Drawer, primitives
├── hooks/                         # usePlotCameraFocus, useServerHealth, useSitePreview
├── preview/                       # Dev/prototype trace preview route (/preview)
├── services/                      # api.ts, projectApi.ts, aiProviderApi.ts, aiService.ts,
│                                  # geocodeApi.ts, siteIntelligenceApi.ts, types.ts,
│                                  # warningReport.ts, planAdvisor.ts, sheetTruth.ts,
│                                  # typologyProgramme.ts, sessionReset.ts, projection.ts, ...
└── components/
    ├── MapCanvas.tsx, MapStyleSelector.tsx, MapPlaceholder.tsx
    ├── AnalysisForm.tsx, AnalysisHUD.tsx, AppHeader.tsx, CoordinatesInput.tsx
    ├── ReportSheet.tsx, BlueprintViewer.tsx, FloorPlanGeneratorCard.tsx, SchemePicker.tsx
    ├── AIProviderSettingsModal.tsx, SaveProjectModal.tsx, SavedProjectsDrawer.tsx
    ├── MethodologyModal.tsx, DownloadReportButton.tsx, SiteMoveDialog.tsx, ...
    ├── map/                       # CaptureHUD, CaptureSheet, TraceToolbar, BoundaryChip,
    │                              # SitePreviewHUD, PresetMenu, mapDrawAdapter, traceHistory
    ├── report/                    # CertificatePanel, LandEconomicsPanel, PlanAdvisorPanel,
    │                              # BlueprintAIInsightsPanel, WarningReportView, DataHealthStrip,
    │                              # ReportHeroHeader, SectionNav, TabContextBar, WindRose, ...
    └── blueprint/                 # useSheetGestures.ts
```

---

## Decoupled AI Adapter Architecture

Engineering calculations are decoupled from LLM narrative synthesis via the Strategy Pattern and `ExecutionResolver`:

```mermaid
classDiagram
    class BaseExplanationAdapter {
        <<abstract>>
        +generate_explanation(data: dict) tuple
    }
    BaseExplanationAdapter <|-- MockExplanationAdapter
    BaseExplanationAdapter <|-- GroqExplanationAdapter
    BaseExplanationAdapter <|-- GeminiExplanationAdapter
    BaseExplanationAdapter <|-- OpenAIExplanationAdapter
    BaseExplanationAdapter <|-- AnthropicExplanationAdapter
    BaseExplanationAdapter <|-- OllamaExplanationAdapter
```

- Anonymous users (or users selecting the deterministic engine) execute `MockExplanationAdapter` with zero external calls.
- Authenticated users with a connected BYOK key run their selected provider; failures or invalid responses automatically fall back to deterministic output with explicit `fallback_reason` provenance.
- See [AI Pipeline & Adapter Architecture](ai-pipeline.md) for full details.

---

## Next Steps

- [Frontend Architecture & Design System](frontend.md)
- [Backend API Reference](backend-api.md)
- [AI Pipeline & Adapter Architecture](ai-pipeline.md)

---

[← Previous: Getting Started](getting-started.md) | [Next: Frontend Architecture →](frontend.md)
