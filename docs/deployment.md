# Production Deployment & Security Model

Deployment architecture, environment configuration, probes, CI gates, and security controls for hosting BuildWise AI in production.

## Table of Contents

- [Production Topology (Vercel + Render + Supabase + Brevo)](#production-topology-vercel--render--supabase--brevo)
- [Environment Configuration](#environment-configuration)
- [Database Setup (Supabase PostgreSQL)](#database-setup-supabase-postgresql)
- [Security Architecture](#security-architecture)
- [Alternative: Self-Hosted Nginx / Caddy + Uvicorn](#alternative-self-hosted-nginx--caddy--uvicorn)
- [PDF Fonts & Memory Sizing](#pdf-fonts--memory-sizing)
- [Health, Readiness & Wake-Up Probes](#health-readiness--wake-up-probes)
- [CI Pipeline](#ci-pipeline)
- [Production Readiness Checklist](#production-readiness-checklist)

---

## Production Topology (Vercel + Render + Supabase + Brevo)

The repository ships infrastructure configuration for split managed hosting:

| Component | Platform | Repository Config | Key Details |
| :--- | :--- | :--- | :--- |
| **Frontend SPA** | Vercel | [`vercel.json`](../vercel.json) (mirrored at [`frontend/vercel.json`](../frontend/vercel.json)) | Rewrites all routes to `/index.html`; sets immutable caching on `/assets/(.*)`, SEO headers on `/sitemap.xml` and `/robots.txt`, and HTTP security headers (`HSTS` with `preload`, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`). |
| **Backend API** | Render (Python Web Service) | [`render.yaml`](../render.yaml) | `rootDir: backend`, `buildCommand: pip install -r requirements.txt`, `startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT`, `healthCheckPath: /health`, `autoDeploy: true`, `plan: free` (512 MB RAM). |
| **Database** | Supabase PostgreSQL | `backend/app/db/supabase_migration.sql` | Pooler connection URL via `DATABASE_URL`; `psycopg` 3 pool (`max_size=5`, SSL required for remote hosts). |
| **Transactional Email** | Brevo v3 API | `backend/app/auth/brevo.py` | Delivers 6-digit email verification and password reset OTPs server-side. |

---

## Environment Configuration

### Backend (Render / Production Host)

| Variable | Value / Source | Notes |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `production` | Enables strict CORS, secure cookie defaults, HSTS, and hides internal tracebacks on `500`. |
| `HOST` | `0.0.0.0` | Required for container/PaaS ingress (`PORT` injected by Render). |
| `PYTHONUNBUFFERED` | `1` | Flushes logs immediately (`render.yaml`). |
| `CORS_ORIGINS` | `https://your-app.vercel.app` | Exact frontend origin(s), no trailing slash. Accepts comma-separated values or a JSON array. |
| `CORS_ORIGIN_REGEX` | *(empty / unset)* | Disabled by default. Leave blank in production and use explicit `CORS_ORIGINS`; if previews are required, scope the regex strictly to your own Vercel team/project hash. |
| `COOKIE_SAMESITE` | `none` | Required for cross-site cookies (Vercel → Render). |
| `COOKIE_SECURE` | `true` | Required when `COOKIE_SAMESITE=none`. |
| `DATABASE_URL` | Supabase pooler URL | `postgresql://...?sslmode=require`. Do **not** leave empty in production (SQLite on ephemeral free-tier disks is non-persistent). |
| `GROQ_ADVISOR_MODEL` | *(optional)* | Overrides the Groq model used by `backend/app/ai/floorplan_advisor.py`. |
| `BETTER_AUTH_SECRET` | `generateValue: true` / 32+ char random | Must not be the default dev placeholder. |
| `BETTER_AUTH_URL` | `https://your-app.vercel.app` | Frontend origin used in CSRF validation. |
| `AI_CREDENTIAL_ENCRYPTION_KEY` | `generateValue: true` / 32+ char random | Derives the AES-256-GCM key for BYOK credentials. Rotating it invalidates previously stored encrypted keys. |
| `DEFAULT_AI_PROVIDER` | `mock` | Keeps baseline usage free and deterministic; users add personal BYOK keys in Settings. |
| `ENABLE_SEGFORMER` | `false` | Required on 512 MB free-tier instances to avoid OOM crashes during `/api/site-vision`. |
| `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME` | Brevo account values | Required for account verification and password reset OTP delivery. |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | *(optional)* | Server-side fallback keys; leave empty for pure BYOK + deterministic operation. |
| `TRUSTED_PROXIES` | *(set explicitly on Render)* | Comma-separated proxy peers allowed to supply `X-Forwarded-For` (`sync: false` in `render.yaml`). Verify Render's ingress peer IP/CIDR in staging logs before configuring; leaving loopback-only collapses all users behind a proxy into one IP rate-limit bucket. |

> [!CAUTION]
> Never set `ENABLE_DEV_OTP_BYPASS=true` in production (runtime guard ignores it and logs a `SECURITY CRITICAL` warning). Never place backend secrets or LLM keys in frontend `VITE_*` variables.

### Frontend (Vercel)

| Variable | Value |
| :--- | :--- |
| `VITE_API_URL` | Deployed backend URL without a trailing slash (e.g., `https://buildwise-api.onrender.com`). |
| `VITE_WAKEUP_URL` | Optional; defaults to `${VITE_API_URL}/api/wake-up`. |

---

## Database Setup (Supabase PostgreSQL)

1. Provision a Supabase project and copy the PostgreSQL Transaction/Session Pooler URL into `DATABASE_URL`.
2. Either apply the checked-in SQL script (`backend/app/db/supabase_migration.sql`) or let `init_db()` create all 9 tables idempotently on backend startup (including `blueprint_versions` and `recommendation_executions`). Both enforce Row Level Security (RLS) with restrictive default-deny policies (`deny_anon_access`, `deny_authenticated_access`) and revoke table/sequence/function privileges from `PUBLIC`, `anon`, and `authenticated`.
3. For pre-existing Supabase databases created before RLS lockdown, run the idempotent remediation migration [`backend/app/db/migrations/001_enable_rls_and_lockdown_public.sql`](../backend/app/db/migrations/001_enable_rls_and_lockdown_public.sql) via Supabase SQL Editor or `psql`. It intentionally omits `FORCE ROW LEVEL SECURITY` so FastAPI's table-owner / `BYPASSRLS` connection continues working, and hardens `public.handle_updated_at()` with `SECURITY INVOKER` and `SET search_path = ''`.
4. Verify connectivity with `GET /api/ready` (`{"status": "ready", "database": "connected"}`).

---

## Security Architecture

- **Server-Side Key Isolation:** Hosted LLM keys and Brevo credentials stay exclusively on the backend. Frontend code reads only `VITE_API_URL` and `VITE_WAKEUP_URL`.
- **Encrypted BYOK Storage:** User-supplied provider keys are encrypted with AES-256-GCM bound to `(user_id, provider)` before storage and are never returned in plaintext.
- **CSRF & Cookies:** Production uses `__Secure-better-auth.session_token` (`HttpOnly`, `Secure`, `SameSite=None`) paired with server-side `Origin`/`Referer` and `Sec-Fetch-Site` validation on cookie-authenticated mutations.
- **Database Isolation & RLS Lockdown:** All 9 `public` tables enable Row Level Security with restrictive default-deny policies blocking `anon`/`authenticated` PostgREST access while preserving FastAPI's backend connection (`backend/tests/auth_db/test_rls_security.py`).
- **Request Limits & Headers:** 10 MB body limit (including streaming transfers), security headers on every response (API HSTS omits `; preload`; Vercel frontend HSTS includes `; preload`), constant-time dummy scrypt checks on unknown sign-in emails, and SSRF validation with IP-pinned transports (`follow_redirects=False`) on custom Ollama URLs.
- **Single-Worker Note:** Rate limiters and short-lived LRU caches (`floorplan`, `layout_critic`, `floorplan_advisor`, `blueprint_ai_advisor`) are per-process in memory. Horizontally scaled multi-worker deployments should back rate limiting and shared caches with an external store (e.g., Redis).

---

## Alternative: Self-Hosted Nginx / Caddy + Uvicorn

### 1. Build Frontend
```bash
cd frontend
npm ci
npm run build
```
Serve `frontend/dist/` as static files with SPA fallback to `/index.html`.

### 2. Reverse Proxy (Nginx Example)
```nginx
server {
    listen 443 ssl http2;
    server_name buildwise.yourdomain.com;

    root /var/www/buildwise/frontend/dist;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### 3. Run Backend
```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```
*(Keep `--workers 1` unless replacing in-memory rate limiters and caches, and keep `TRUSTED_PROXIES` matched to your reverse proxy IP.)*

---

## PDF Fonts & Memory Sizing

ReportLab embeds Inter TrueType fonts from **`backend/app/assets/fonts/`**:
- `Inter-Regular.ttf`
- `Inter-Medium.ttf`
- `Inter-SemiBold.ttf`
- `Inter-Bold.ttf`

If any font file is missing in a deployed image, ReportLab falls back to Helvetica with degraded typography.

- Vector PDF compilation uses `io.BytesIO` in a worker thread (`asyncio.to_thread`) and typically consumes ~25–60 MB per concurrent build.
- Blueprint generation uses an `asyncio.Semaphore(1)` and a `35s` solver timeout to protect memory on constrained hosts.

---

## Health, Readiness & Wake-Up Probes

| Endpoint | Purpose | Checks DB? | Expected Response |
| :--- | :--- | :---: | :--- |
| `GET /`, `GET /health`, `GET /api/health` | Liveness probe (`render.yaml` uses `/health`) | No | `200 OK` (`status: "healthy"`, `version: "1.1.0"`, `ai_adapters_available`) |
| `GET /ready`, `GET /api/ready` | Readiness probe | Yes (`SELECT 1`, 2s timeout) | `200 OK` (`ready`) or `503` (`degraded`) |
| `GET`/`POST`/`HEAD /api/wake-up` | Render free-tier cold-start wake trigger (`45/min`) | No | `200 OK` (`status: "online"`) |

---

## Automatic Sitemap & SEO

Public indexable routes and SEO validation are centralized in [`frontend/scripts/sitemap.cjs`](../frontend/scripts/sitemap.cjs) (zero external dependencies), anchored to `https://buildwise-studio.vercel.app` and cross-checked against `frontend/index.html`, `frontend/public/robots.txt`, and `frontend/src/RouterRoot.tsx`.

- **Build-time generation:** `sitemapPlugin()` in [`frontend/vite.config.ts`](../frontend/vite.config.ts) runs `writeAndValidateSitemap()` during `npm run build`, emitting a validated `dist/sitemap.xml` immediately on every Vercel push/deploy (preserving the committed `<lastmod>` if a shallow clone has no commit matching a route's source paths).
- **Repository sync (GitHub Actions):** [`.github/workflows/update-sitemap.yml`](../.github/workflows/update-sitemap.yml) triggers on pushes to `main`/`master` touching public-page or SEO files (`frontend/src/landing/**`, `frontend/src/RouterRoot.tsx`, `frontend/index.html`, `frontend/public/brand/**`, `frontend/public/robots.txt`, `frontend/public/sitemap.xml`, `frontend/scripts/sitemap.cjs`). It checks out full history (`fetch-depth: 0`), runs `--write` and `--check`, and commits `[skip ci]` only when `frontend/public/sitemap.xml` actually changed (preventing empty commits and CI loops).
- **Meaningful `lastmod` only:** `<lastmod>` advances only when commits touch a route's listed `sources` (e.g., `frontend/src/landing`, `frontend/index.html`, `frontend/public/brand` for `/`). `<priority>` and `<changefreq>` are intentionally omitted.
- **Local commands (from `frontend/`):**
  ```bash
  npm run sitemap:generate   # regenerate & validate public/sitemap.xml
  npm run sitemap:check      # validate public/sitemap.xml without modifying
  npm run test:sitemap       # run regression suite (included in npm run gates)
  ```
- **Required GitHub setting:** Enable **Settings → Actions → General → Workflow permissions → Read and write permissions** so the bot commit can push back to `main`.

---

## CI Pipeline

Defined in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) on pushes to `master`/`main` and pull requests:
- **`backend-tests` (Python 3.12):** Installs `backend/requirements-dev.txt` (includes `-r requirements.txt` plus `pytest`, `pytest-asyncio`, `pypdf`), runs `python scripts/qa_gates.py`, and runs `pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940` (`pillow` `ImageMath` CVE with no upstream fix; BuildWise does not call `PIL.ImageMath` or accept untrusted TIFF uploads).
- **`frontend-build` (Node 22):** Runs `npm ci`, `npm run lint`, `npm run gates`, `npm run lint:tokens`, `npm run lint:emoji`, `npm run lint:css`, `npm run lint:material`, and `npm run check:contrast`.

---

## Production Readiness Checklist

- [ ] `ENVIRONMENT=production`, `HOST=0.0.0.0`, `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`.
- [ ] `BETTER_AUTH_SECRET` and `AI_CREDENTIAL_ENCRYPTION_KEY` set to unique 32+ character random values.
- [ ] `DATABASE_URL` points to PostgreSQL with SSL enabled; `/api/ready` returns `200`.
- [ ] `CORS_ORIGINS` and `BETTER_AUTH_URL` match the exact deployed frontend URL.
- [ ] `BREVO_API_KEY` and `BREVO_SENDER_EMAIL` configured; `ENABLE_DEV_OTP_BYPASS` unset/`false`.
- [ ] `ENABLE_SEGFORMER=false` on memory-constrained hosts (512 MB RAM).
- [ ] `VITE_API_URL` configured in Vercel before building the frontend.
- [ ] `backend/app/assets/fonts/Inter-*.ttf` present in the backend runtime.

---

[← Previous: Testing & Quality Assurance](testing.md) | [First Guide: Getting Started →](getting-started.md)
