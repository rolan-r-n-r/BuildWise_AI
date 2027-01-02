# Frontend Architecture & Design System

Guide to the BuildWise AI frontend (`frontend/`): routing, design tokens, container-query responsive layout, MapLibre cartography, component inventory, and client services.

## Table of Contents

- [Design Philosophy & Tokens](#design-philosophy--tokens)
- [Routing & Code Splitting](#routing--code-splitting)
- [Responsive Layout Guardrails](#responsive-layout-guardrails)
- [Component Inventory](#component-inventory)
- [Key Subsystems](#key-subsystems)
- [State, Auth & API Services](#state-auth--api-services)
- [Next Steps](#next-steps)

---

## Design Philosophy & Tokens

BuildWise AI uses a restrained, architectural-instrument design system defined in `frontend/src/index.css` and mirrored in `frontend/src/design/tokens.ts`. The marketing landing page (`/`) is intentionally porcelain light-only; the workspace (`/app`) supports light and dark themes (`[data-theme="light"]` / `[data-theme="dark"]`).

- **Typography:** `'IBM Plex Sans', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif`.
- **Static Enforcement:** `npm run lint:tokens`, `npm run lint:material`, `npm run lint:css`, `npm run lint:emoji`, and `npm run check:contrast` enforce design token discipline, WCAG contrast, and surface classification.

### Core Light Tokens (`frontend/src/index.css`)

| Token | Value | Role |
| :--- | :--- | :--- |
| `--bg-page` | `#F6F5F1` | Porcelain page background |
| `--surface` / `--card-bg` | `#FFFFFF` | Card and panel fill |
| `--panel` | `rgba(255, 255, 255, 0.82)` | Translucent chrome overlay |
| `--surface-overlay` | `rgba(255, 255, 255, 0.92)` | Floating pills/chips over maps |
| `--hairline` | `#E4E3DE` | Hairline border |
| `--text-1` / `--text-2` / `--text-3` | `#17191D` / `#5B6068` / `#636870` | Primary, secondary, muted inks (AA verified) |
| `--accent` / `--accent-ink` | `#2257D6` / `#1B49B8` | Primary interactive accent |
| `--semantic-green` / `-amber` / `-red` | `#2A7B52` / `#C67A10` / `#C9342B` | Status colors (paired with `-ink` tokens) |
| `--blueprint-bg` | `#F4F5F2` | Paper blueprint canvas |
| `--sheet-bg` | `#FFFFFF` | ReportSheet modal surface |

### Core Dark Tokens (`[data-theme="dark"]`)

| Token | Value | Role |
| :--- | :--- | :--- |
| `--bg-page` | `#0B0F17` | Deep slate workspace canvas |
| `--surface` / `--card-bg` | `#171F2C` / `#111722` | Elevated surface and card fill |
| `--panel` | `rgba(17, 23, 34, 0.80)` | Translucent dark chrome |
| `--hairline` | `#273142` | Hairline border |
| `--text-1` / `--text-2` / `--text-3` | `#F2F4F7` / `#A2ACBA` / `#94A3B8` | Primary, secondary, muted inks |
| `--accent` | `#6594F5` | Primary interactive accent |
| `--semantic-green` / `-amber` / `-red` | `#36A86E` / `#E59B2C` / `#E5534B` | Status colors |
| `--blueprint-bg` | `#0B132B` | CAD blueprint canvas |
| `--sheet-bg` | `#0D121B` | ReportSheet modal surface |

Motion and density tokens (`--motion-duration-*`, `--motion-ease-*`, `--density-row-h: 40px`, `--touch-target: 44px`) are defined in `frontend/src/index.css` and `frontend/src/design/tokens.ts`.

---

## Routing & Code Splitting

`frontend/src/RouterRoot.tsx` lazy-loads every route into isolated chunks (verified by `npm run assert:bundle`):

| Route | Component | Access | Purpose |
| :--- | :--- | :--- | :--- |
| `/` | `LandingPage` | Public | Scrolling marketing landing page (Lenis-smoothed, 3D `HeroModel`, `StandardsSection`, `ServerStatusWidget`). |
| `/sign-in` | `SignInPage` | Public | Email/password login. |
| `/sign-up` | `SignUpPage` | Public | Account registration (redirects to OTP verification). |
| `/verify-email` | `VerifyEmailPage` | Public | 6-digit email OTP verification. |
| `/forgot-password` | `ForgotPasswordPage` | Public | Password reset OTP request. |
| `/reset-password` | `ResetPasswordPage` | Public | OTP verification and new password submission. |
| `/app` | `ProtectedApp` → `App` | Authenticated + Verified | Full MapLibre site-analysis and blueprint workspace. Redirects unauthenticated users to `/sign-in` and unverified users to `/verify-email`. |
| `/preview` | `PreviewTrace` | Dev / `VITE_PREVIEW_PROTOTYPES=1` | Trace stage prototype. |
| `*` | `NotFoundPage` | Public | 404 fallback (`noindex, nofollow`). |

`updateDocumentSEO()` manages `<title>`, `robots`, `googlebot`, `og:url`, and canonical links per route. Public indexable routes and `sitemap.xml` generation/validation are centralized in [`frontend/scripts/sitemap.cjs`](../frontend/scripts/sitemap.cjs) (see [`docs/deployment.md`](deployment.md#automatic-sitemap--seo)).

---

## Responsive Layout Guardrails

Detailed rules live in [`frontend/README.md`](../frontend/README.md):

- **Container queries inside constrained surfaces:** Fixed-width rails and drawers use `@tailwindcss/container-queries` (`@container`, `@sm:`, `@md:`, `@lg:`) instead of viewport breakpoints (`sm:`, `md:`, `lg:`).
- **Scroll/overflow semantics:** Scrolling rails use `overflow-y-auto overflow-x-clip overscroll-contain`; only the center map section uses `overflow-hidden`.
- **Accessibility & reduced motion:** `prefers-reduced-motion` respected via Framer Motion; WCAG AA contrast and 44×44 px tap targets checked by automated audits.

---

## Component Inventory

### Workspace Core (`frontend/src/components/`)

| Component | File | Responsibility |
| :--- | :--- | :--- |
| **AppHeader** | `AppHeader.tsx` | Workspace header, theme toggle, active AI provider badge, account/settings triggers, saved projects trigger. |
| **MapCanvas** | `MapCanvas.tsx` | MapLibre GL viewport, basemap compositing, 3D buildings/terrain, plot marker, boundary overlays, and fallbacks. |
| **MapStyleSelector** | `MapStyleSelector.tsx` | Radio popover switching `Standard`, `Satellite`, and `Terrain`. |
| **AnalysisForm** | `AnalysisForm.tsx` | Sidebar form for typology, built-up area, storeys, quality grade, coverage, client notes, and boundary actions. |
| **CoordinatesInput** | `CoordinatesInput.tsx` | Direct WGS84 latitude/longitude input and validation. |
| **AnalysisHUD** | `AnalysisHUD.tsx` | Floating summary metric pill with quick access to `ReportSheet`. |
| **ReportSheet** | `ReportSheet.tsx` | Full-screen modal feasibility dossier across 4 tabs (plus print-all view for `window.print()`). |
| **FloorPlanGeneratorCard** | `FloorPlanGeneratorCard.tsx` | Blueprint configuration, generation controls, `Generated as` strip, version history/restore, and warning drawer. |
| **BlueprintViewer** | `BlueprintViewer.tsx` | Interactive SVG blueprint viewer with CAD/Paper modes, pan/zoom gestures (`blueprint/useSheetGestures.ts`), progressive reveal, validation highlight overlays, and room inspector. |
| **SchemePicker** | `SchemePicker.tsx` | Ranked alternative schemes (`max_area`, `max_light_vent`, `max_vastu`) that re-solve the plate. |
| **AIProviderSettingsModal** | `AIProviderSettingsModal.tsx` | BYOK provider management (connect, validate, disconnect, choose default model/provider). |
| **SaveProjectModal** / **SavedProjectsDrawer** | `SaveProjectModal.tsx`, `SavedProjectsDrawer.tsx` | Save/overwrite, search, bookmark, load, delete, and export PDFs for saved studies. |
| **MethodologyModal** | `MethodologyModal.tsx` | Engineering formulas, weights, and code citations. |
| **RiskMatrix** / **CostBreakdownTable** / **LandValueCard** / **HazardProfileCard** / **OrientationCompass** / **VastuAdvisoryCard** / **VastuReconciliationSection** / **SiteVisionCard** / **RecommendationPanel** | Respective `.tsx` files | Analytical cards rendered across rails and dossier tabs. |
| **DataSourcesDisclosure** / **StatusBanner** / **DownloadReportButton** / **ConfirmResetDialog** / **SiteMoveDialog** / **AssistedBar** / **ConstraintChips** / **EmptyState** / **ErrorBoundary** | Respective `.tsx` files | Provenance, degraded-mode warnings, PDF export, reset/site-move confirmation, and constraint badges. |

### Map Subcomponents (`frontend/src/components/map/`)
`CaptureHUD`, `CaptureSheet`, `TraceToolbar`, `BoundaryChip`, `PresetMenu`, `SitePreviewHUD`, `sitePreviewOverlay`, `mapDrawAdapter`, `traceGestures`, `traceHistory`, `capturePulse`.

### Report Subcomponents (`frontend/src/components/report/`)
`ReportHeroHeader`, `SectionNav`, `TabContextBar`, `ResultsSummary`, `DataHealthStrip`, `BlueprintResultsView` (4-section progressive-disclosure results shell: Overview, Status, Fix & Improve, Technical Details), `TechnicalDetailsSection` (9 collapsed-by-default subsections), `CertificatePanel`, `LandEconomicsPanel`, `DesignValidationPanel` (7-category validation report, filters, requirement overrides, 13-dimension quality scorecard, geometry highlight triggers), `PlanAdvisorPanel` (measured remediation + transactional execute), `BlueprintAIInsightsPanel` (7-category warning analysis), `WarningReportView`, `PlanVerdictChip`, `ProvenanceFactorCard`, `ProvenanceFooter`, `SeismicZoneChip`, `WindRose`, `CostRangeBar`, `MethodologyPopover`, `UnitToggle`, `svgSanitize`, `blueprintReveal`, `blueprintViewMode`, `statusTaxonomy`, `dataHealth`.

---

## Key Subsystems

### MapCanvas & Basemap Modes
`MapStyleSelector.tsx` switches between three MapLibre modes:
1. **Standard:** OpenFreeMap vector tiles (`liberty` light / `dark` dark) with 3D extruded buildings (`fill-extrusion`). Falls back automatically to OpenStreetMap / CartoDB Dark raster tiles if OpenFreeMap fails to load.
2. **Satellite:** Esri World Imagery raster base with vector base fills/labels hidden and street lines re-projected on top (3D building extrusions disabled).
3. **Terrain:** OpenTopoMap contours paired with AWS Terrain Tiles (Terrarium DEM) for `setTerrain` 3D relief and hillshade.

### ReportSheet Tabs
`ReportSheet.tsx` organizes the dossier into **4 top-level tabs** (segmented control on ≥1024px desktop, horizontal strip below 1024px):
1. **Overview** — section anchors: `Summary`, `Factors`, `Recommendations`
2. **Hazards** — IS 1893 seismic zone, USGS history, GloFAS flood, ERA5 storm
3. **Ecology** — Sentinel-2 vegetation/water/built-up screening, orientation, wind rose
4. **Cost & Plan** — section anchors: `Estimate`, `Cost Breakdown`, `Land Value`, `Certificate`, `Land & Space`, `Blueprint`

### BlueprintViewer
Renders server-generated SVG blueprints sanitized via `svgSanitize.ts`:
- Dual **CAD** (dark blueprint) and **Paper** (high-contrast print) modes (`blueprintViewMode.ts`).
- Progressive layer reveal (`blueprintReveal.ts`) and touch/pointer pan-zoom (`useSheetGestures.ts`).
- Room inspector showing resolved `SpaceIdentity`, clear area, openings, shafts, and furniture.

---

## State, Auth & API Services

State is managed with React hooks and reducers (e.g., `services/sessionReset.ts` and `services/sessionPrefs.ts`) without a separate global store library.

- **Auth Client:** `frontend/src/lib/auth-client.ts` creates the Better Auth React client pointed at `env.VITE_API_URL` with `emailOTPClient()`.
- **API Modules (`frontend/src/services/`):**
  - `api.ts`: Core analysis, floorplan, design validation (`validateFloorPlan`), PDF report, site vision, remediation, recommendation execution, advisory, and AI warning analysis calls.
  - `projectApi.ts`: Saved projects CRUD, PDF export, blueprint version list/detail/restore, and execution audit trail.
  - `aiProviderApi.ts`: `/api/ai/*` BYOK credential and preference management.
  - `geocodeApi.ts`: `/api/geocode` and `/api/geocode/reverse`.
  - `siteIntelligenceApi.ts`: `/api/nearest-road` and `/api/site/preview`.
  - `serverHealthService.ts`: Backend health and wake-up probing.
- **Shared Domain Parity:** `designValidation.ts`, `issueAggregation.ts`, `typologyProgramme.ts`, `warningReport.ts`, `planAdvisor.ts`, `validationGateUI.ts`, `sheetTruth.ts`, `projection.ts`, `boundaryIO.ts`, and `coordinateGuard.ts` are pinned to backend contracts via Node unit/contract suites.

---

## Next Steps

- [Backend API Reference](backend-api.md)
- [AI Pipeline & Adapter Architecture](ai-pipeline.md)
- [Map & Geospatial Data Architecture](map-and-data.md)

---

[← Previous: System Architecture](architecture.md) | [Next: Backend API Reference →](backend-api.md)
