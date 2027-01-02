# Backend API Reference

REST API reference for the BuildWise AI FastAPI backend (`backend/app/main.py`, `backend/app/auth/routes.py`, `backend/app/ai/routes.py`).

## Table of Contents

- [Middleware & Security Controls](#middleware--security-controls)
- [Health, Readiness & Status Endpoints](#health-readiness--status-endpoints)
- [Geocoding & Site Intelligence Endpoints](#geocoding--site-intelligence-endpoints)
- [Core Analysis, Vision & PDF Report Endpoints](#core-analysis-vision--pdf-report-endpoints)
- [Blueprint, Remediation & AI Advisor Endpoints](#blueprint-remediation--ai-advisor-endpoints)
- [Authentication Endpoints (`/api/auth/*`)](#authentication-endpoints-apiauth)
- [BYOK AI Provider Endpoints (`/api/ai/*`)](#byok-ai-provider-endpoints-apiai)
- [Projects, Versions & Execution Audit Endpoints (`/api/projects/*`)](#projects-versions--execution-audit-endpoints-apiprojects)
- [Error & Fallback Contract](#error--fallback-contract)

---

## Middleware & Security Controls

### CORS
Configured in `backend/app/main.py` using `settings.CORS_ORIGINS` (accepts comma-separated list or JSON array) and optional `settings.CORS_ORIGIN_REGEX` (disabled / empty by default so untrusted lookalike Vercel subdomains are never matched).
- In **development**, `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:4173`, and `http://127.0.0.1:4173` are always included.
- In **production**, only explicit origins from `CORS_ORIGINS` (excluding `*`) and full matches of an explicitly configured `CORS_ORIGIN_REGEX` are permitted.
- Exposes header `X-Buildwise-Report-Cache` (`hit` or `miss`).

### CSRF Origin Protection
For mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) carrying a session cookie (`better-auth.session_token` or `__Secure-better-auth.session_token`), `csrf_origin_protection` validates `Origin` or `Referer` against trusted origins (`ALLOWED_ORIGINS`, `BETTER_AUTH_URL`, request base URL, and `fullmatch` against an explicitly configured `CORS_ORIGIN_REGEX`). Explicit `Sec-Fetch-Site: cross-site` is rejected in all environments; missing `Origin`/`Referer` on cookie mutations is rejected in production (except public credential/OTP auth endpoints). Failures return `403`.

### HTTP Security Headers & Body Size Limit
- Every response sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=(self)`, plus `Strict-Transport-Security: max-age=31536000; includeSubDomains` in production (Vercel adds `; preload` on frontend responses).
- Request bodies are capped at **10 MB** (`413 Payload Too Large`), enforced for both `Content-Length` and chunked/streaming transfers.
- Non-finite floats (`NaN`/`Infinity`) in JSON validation errors are sanitized to return structured `422` responses instead of `500`.

### Rate Limiting
Sliding-window in-memory limiters key off client IP resolved via `TRUSTED_PROXIES` (`X-Forwarded-For` is trusted only from configured proxy peers) — and scope compute/AI limiters by verified user ID when authenticated. Exceeding a budget returns `429 Too Many Requests` with a `Retry-After` header (in seconds).

| Scope | Limit | Window |
| :--- | :---: | :---: |
| Core analysis & recommendation execution (`/api/analyze`, `/api/floorplan/recommendations/execute`) | 30 req / IP | 60s |
| Floor plan solver & remediation (`/api/generate-floorplan`, `/api/floorplan/remediation`) | 20 req / user or IP | 60s |
| PDF report compilation (`/api/report`) | 20 req / user or IP | 60s |
| Satellite vision (`/api/site-vision`) | 15 req / user or IP | 60s |
| AI assistant (`/api/floorplan/advisory`, `/api/floorplan/ai-analysis`, `/api/parse-requirements`) | 30 req / user or IP | 60s |
| Map proxy endpoints (`/api/nearest-road`, `/api/geocode/reverse`) | 60 req / IP | 60s |
| Wake-up probe (`/api/wake-up`) | 45 req / IP | 60s |
| BYOK validation & connection (`/api/ai/validate`, `POST /api/ai/providers`) | 20 req / user (bounded 2,048-user LRU) | 60s |
| Auth `sign-in`, `sign-up`, `reset-password` | 5 req / IP (dual IP+email on sign-in) | 60s |
| Auth `send-verification-otp` | 3 req / IP+email | 60s |
| Auth `verify-email` | 10 req / IP & email | 60s |

*(Auth limiters are bypassed during `pytest` / `ENVIRONMENT=test` runs.)*

---

## Health, Readiness & Status Endpoints

| Method | Path | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` / `HEAD` | `/`, `/health`, `/api/health` | Public | Lightweight liveness probe (no DB or external I/O). Returns `HealthResponse`. |
| `GET` | `/ready`, `/api/ready` | Public | Readiness probe; executes `SELECT 1` with a 2-second timeout. Returns `200` or `503`. |
| `GET` / `POST` / `HEAD` | `/api/wake-up` | Public | Cold-start wake probe for sleeping instances (rate-limited at `45/min`). |
| `GET` | `/api/status` | Optional | Server AI key flags, BYOK capability, and (when authenticated) user's connected providers, preferred provider/model, and model map. |

Example `GET /api/health` response:

```json
{
  "status": "healthy",
  "version": "1.1.0",
  "message": "BuildWise backend is operational",
  "ai_adapters_available": ["mock", "groq", "gemini", "openai", "anthropic", "ollama"],
  "active_default_ai": "mock"
}
```

---

## Geocoding & Site Intelligence Endpoints

| Method | Path | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/geocode?q=...` | Public | Forward-geocoding proxy: Nominatim (1 req/s throttle) with Photon fallback, 24h LRU cache. |
| `GET` | `/api/geocode/reverse?lat=...&lon=...` | Public | Reverse-geocode probe (warns on open-water coordinates; `60/min` proxy limit). |
| `GET` | `/api/nearest-road?lat=...&lon=...` | Public | Overpass nearest-road proxy (500 m radius, 24h cache, `60/min` proxy limit). Never fabricates a bearing; returns `found: false` and `degraded: true` when unavailable. |
| `POST` | `/api/site/preview` | Public | Hash-cached deterministic setback/buildable/footprint preview (`SitePreviewRequest` → `SitePreviewResponse`). No LLM, no network, no floor solve. Returns `422` on statutory boundary violations. |

---

## Core Analysis, Vision & PDF Report Endpoints

### `POST /api/analyze`

Runs the full site feasibility analysis (8 concurrent upstream telemetry fetches, MCDA scoring, orientation, CPWD cost, risks, hazard profile, land value, Vastu, traceable recommendations, and `ExecutionResolver` commentary with numeric redaction). Rate-limited at `30/min`. Auth optional (required to use saved BYOK keys in production).

Request body (`AnalysisRequest`, `backend/app/schemas/request.py`):

```json
{
  "latitude": 12.9716,
  "longitude": 77.5946,
  "built_up_area_sqft": 2000.0,
  "quality_grade": "standard",
  "building_typology": "residential_single",
  "floors": 2,
  "ground_coverage_ratio": 0.60,
  "plot_area_sqft": 3000.0,
  "override_land_rate_per_sqft": null,
  "ai_provider": "deterministic",
  "ai_model": null,
  "client_requirements": null,
  "boundary": null
}
```

Key constraints:
- `latitude`: `-90.0` to `90.0` (required, finite)
- `longitude`: `-180.0` to `180.0` (required, finite)
- `built_up_area_sqft`: `500.0` to `50000.0` (required, finite)
- `quality_grade`: `"basic" | "standard" | "premium"` (default `"standard"`) — drives finish schedule and CPWD cost rate band only, not room geometry
- `building_typology`: `"residential_single" | "residential_multi" | "commercial" | "industrial"` (also accepts canonical `T1_SINGLE_FAMILY`–`T4_WAREHOUSE` and legacy aliases; see `backend/app/schemas/typology.py`)
- `floors`: integer `1` to `4` (default `1`)
- `ground_coverage_ratio`: `0.40` to `0.75` (default `0.60`)
- `plot_area_sqft`: optional, `200.0` to `100000.0`
- `override_land_rate_per_sqft`: optional, `10.0` to `500000.0` (INR/sq ft)
- `ai_provider`: `"mock" | "deterministic" | "groq" | "gemini" | "openai" | "anthropic" | "ollama"` (default `"deterministic"`)
- `client_requirements`: optional string, max `240` chars
- `boundary`: optional `BoundarySummary` (`vertices` 3–64 local ENU points, `origin_lat`, `origin_lon`, `shape_type`, `area_sqm`, `perimeter_m`, `source`, optional `frontage_edge_index`)

Response (`AnalysisResponse`) includes:
- `request_id`, `timestamp`, `coordinates`, `formatted_address`, `storeys`, `building_typology`
- `overall_suitability_score`, `suitability_verdict`, `feasibility_score` (deterministic rounded int)
- `factors` (5 `FactorScore` items: `slope` 0.25, `flood_risk` 0.20, `road_access` 0.25, `environmental_comfort` 0.20, `facility_proximity` 0.10)
- `orientation`, `cost_estimate` (plus `cost_breakdown`), `risks`, `hazard_profile`, `land_value`, `vastu_advisory` (plus `vastu_compliance`)
- `recommendation_items`, `detailed_recommendations`, `structural_recommendations`, `engineering_summary`, `structured_narrative`
- `parameter_reflection`, `methodology` (single-source slope formula), `data_sources` (per-upstream fetch timestamps & fallback flags)
- `boundary_summary`, `degraded_mode`, `warnings`, `ai_metadata` (including `narrative_class: "advisory_non_certified"` and `narrative_redactions`)

### `POST /api/site-vision`

Sentinel-2 L2A ecological analysis (240 m × 240 m windowed COG fetch, NDVI/NDWI/NDBI indices, optional SegFormer-B0 when `ENABLE_SEGFORMER=true`, tree/water polygon vectorization, and footprint preservation plan). Cached 7 days on a `0.002°` spatial grid + `scene_id`.

Request (`SiteVisionRequest`): `latitude`, `longitude`, optional `plot_area_sqft`, `mode_override` (`"index-only"` / `"segformer"`), `orientation_deg`.

Response (`SiteVisionResponse`): `mode` (`"index-only" | "segformer" | "unavailable"`), `scene_metadata`, `green_cover_pct`, `water_cover_pct`, `built_up_pct`, `tree_clusters`, `water_bodies`, `preservation_plan`, `warnings`, `timing_ms`.

### `POST /api/report`

Compiles and streams a ReportLab vector PDF feasibility dossier (`application/pdf`, `X-Buildwise-Report-Cache: hit|miss`). Runs PDF synthesis in a worker thread (`asyncio.to_thread`) with a bounded content-addressed LRU cache (`REPORT_CACHE_MAX_ENTRIES = 8`).

Request (`ReportRequest`): `analysis_data` (required JSON object), optional `site_vision`, optional `floor_plan`. Returns `422` for malformed coordinates or non-numeric `overall_suitability_score`.

---

## Blueprint, Remediation & AI Advisor Endpoints

| Method | Path | Auth | Description |
| :--- | :--- | :---: | :--- |
| `POST` | `/api/generate-floorplan` (`?format=json\|pdf`) | Optional | Runs `SoleGeometryEngine` via `solve_with_escalation()` under a shared concurrency semaphore (`asyncio.Semaphore(1)`, `35s` solver timeout, `45s` total; `504` on timeout). JSON responses include `design_validation` (version-bound Intelligent Design Validation Engine report, non-blocking) and use a 5-minute LRU cache (`max=32`) and in-flight request coalescing unless `bypass_cache=true`. Setting `format=pdf` streams a dossier PDF (and can export a pre-generated `exported_plan` or `multi_storey` without re-solving). Returns `422` on `DesignInfeasibleError` or hard constraint violation. |
| `POST` | `/api/floorplan/validate` | Optional* | Re-runs the Intelligent Design Validation Engine (`ValidateFloorPlanRequest` → `DesignValidationReport`) without re-solving. Accepts a full `FloorPlanResponse`, normalized `floors`, or single-floor `rectangles` payload plus bounded `config_overrides`. Rate-limited at `20/min`. *Authentication and project ownership are required (`401`/`404`) when `project_id` is supplied.* Returns `422` on malformed structure or invalid overrides. |
| `POST` | `/api/floorplan/remediation` | Public | Deterministic dry-run remediation options (`RemediationIn`), each re-solved with only its validated input patch changed (`30s` endpoint budget override over module default `28.0s`, `max_workers=2`, `35s` timeout, `45s` total under shared semaphore). |
| `POST` | `/api/floorplan/recommendations/execute` | Optional* | Transactionally executes an engine-verified recommendation (`RecommendationExecuteIn`) and returns an `ExecutionReceipt`. Rate-limited at `30/min`. *Authentication and project ownership are required (`401`/`404`) when `project_id` is supplied.* |
| `POST` | `/api/floorplan/advisory` | Optional | Generates `advisory_non_certified` narrative wording over the engine's blocking reasons and measured remediation options (`AdvisoryIn` → `AdvisoryOut`). Never blocks the plan; falls back to `narrative: null`. |
| `POST` | `/api/floorplan/ai-analysis` | Optional | Categorizes blueprint warnings into 7 architectural categories with root-cause grouping and prioritized actions (`BlueprintAIAnalysisRequest` → `BlueprintAIAnalysisResponse`). |
| `POST` | `/api/parse-requirements` | Optional | Extracts `ExtractedClientConstraints` from free-text `requirements_text` using the caller's requested or preferred BYOK provider (defaults to `ai_provider: null`, resolving user preference or deterministic fallback parser). |

---

## Authentication Endpoints (`/api/auth/*`)

Implemented in `backend/app/auth/routes.py` for compatibility with the Better Auth React client (`emailOTPClient` plugin). Session cookies are HTTP-only (`better-auth.session_token` locally; `__Secure-better-auth.session_token` in HTTPS/production). `Bearer <token>` headers are also accepted on session lookups.

| Method | Path | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/auth/ok` | Public | Returns `{"ok": true}`. |
| `POST` | `/api/auth/sign-up/email` | Public | Registers account (`password` ≥ 8 chars), creates unverified user + scrypt hash, dispatches 6-digit OTP via Brevo. Does **not** set a session cookie until verified. |
| `POST` | `/api/auth/sign-in/email` | Public | Verifies credentials (constant-time dummy scrypt check on missing users). Returns `403 EMAIL_NOT_VERIFIED` and sends a fresh OTP if unverified. Sets session cookie on success (`rememberMe` defaults to `false` → 1-day TTL; `true` → 7-day TTL). |
| `POST` | `/api/auth/sign-out` | Session/Cookie | Deletes session record, invalidates session cache, clears cookies. |
| `GET` | `/api/auth/get-session` | Session/Cookie | Returns `{ session, user }` for valid, unexpired, verified sessions; otherwise `null`. |
| `GET` | `/api/auth/me` | Required | Returns authenticated user profile (`id`, `name`, `email`, `email_verified`, `image`). |
| `POST` | `/api/auth/email-otp/send-verification-otp` | Public | Issues a hashed single-use 6-digit OTP (5 min TTL, max 5 attempts) for `email-verification` or `forget-password`. Always returns `{"success": true}` to prevent user enumeration. |
| `POST` | `/api/auth/email-otp/verify-email` | Public | Verifies OTP, marks `emailVerified = 1`, invalidates OTP, and establishes a session cookie. |
| `POST` | `/api/auth/email-otp/reset-password` | Public | Verifies OTP, updates password hash, invalidates OTP, and revokes all active sessions for the user. |

---

## BYOK AI Provider Endpoints (`/api/ai/*`)

Implemented in `backend/app/ai/routes.py`. All endpoints except `/providers` require an authenticated, verified user. Plaintext API keys are never returned.

| Method | Path | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/ai/providers` | Public | Catalog of supported providers (`deterministic`, `groq`, `gemini`, `openai`, `anthropic`, `ollama`) and metadata. |
| `GET` | `/api/ai/config` | Required | Authenticated user's saved provider summaries (`key_hint`, `status`, `selected_model`, `base_url`) and active preference. |
| `POST` | `/api/ai/validate` | Required | Validates a submitted or saved API key / Ollama URL against the upstream provider (`20/min` limit). Updates saved status when testing a stored key. |
| `POST` | `/api/ai/providers` | Required | Encrypts (AES-256-GCM bound to user+provider) and saves a BYOK credential (`201 Created`, `20/min` limit). Validates SSRF rules for Ollama custom URLs. Automatically sets it as active preference. |
| `DELETE` | `/api/ai/providers/{provider}` | Required | Deletes a saved BYOK credential and reverts preference to `deterministic` if it was active. |
| `PUT` | `/api/ai/preference` | Required | Updates `preferred_provider`, `preferred_model`, and `fallback_to_deterministic`. |

---

## Projects, Versions & Execution Audit Endpoints (`/api/projects/*`)

All endpoints require authentication and enforce strict per-user ownership (IDOR-protected; unowned IDs return `404`).

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/projects` (`?overwrite=false`) | Creates a saved project study (`201`). Returns `409 PROJECT_NAME_EXISTS` on per-user name collision unless `overwrite=true`. |
| `PUT` | `/api/projects/{project_id}` | Overwrites an existing owned project study with updated parameters and results. |
| `GET` | `/api/projects` (`?bookmarked=false&search=&limit=50&offset=0`) | Lists owned project summaries (`limit` 1–100). |
| `GET` | `/api/projects/{project_id}` | Fetches full project detail including boundary, analysis, floorplan, and site vision payloads. |
| `PATCH` | `/api/projects/{project_id}` | Updates `name`, `description`, or `is_bookmarked`. |
| `DELETE` | `/api/projects/{project_id}` | Deletes an owned project (cascades to versions and executions). |
| `GET` | `/api/projects/{project_id}/report` | Compiles and streams the project's ReportLab PDF dossier. |
| `GET` | `/api/projects/{project_id}/versions` (`?limit=50`) | Lists immutable blueprint versions for the project (`limit` 1–200). |
| `GET` | `/api/projects/{project_id}/versions/{version_id}` | Fetches one immutable blueprint version snapshot. |
| `POST` | `/api/projects/{project_id}/versions/{version_id}/restore` | Restores an older version by **appending** a new immutable version and updating active state. |
| `GET` | `/api/projects/{project_id}/executions` (`?limit=50`) | Lists recommendation execution audit entries for the project (`limit` 1–200). |

---

## Error & Fallback Contract

External telemetry failures and LLM errors never crash `/api/analyze`:

- `degraded_mode`: `true` if any external telemetry source (geocode, elevation, climate, hazard telemetry, or road approach) fell back to a modelled/synthetic response.
- `warnings`: human-readable notices naming every fallback or boundary discrepancy.
- `data_sources`: per-source `{ source, fetched_at, is_fallback }` map so disclosures show real fetch timestamps.
- `ai_metadata.provider_used`: identifies the real execution source (`deterministic_engine`, `mock`, `groq`, `gemini`, `openai`, `anthropic`, `ollama`, `mock_fallback`, `deterministic_fallback`, or `mock_fallback_validation_error`).

---

[← Previous: Frontend Architecture](frontend.md) | [Next: AI Pipeline & Adapters →](ai-pipeline.md)
