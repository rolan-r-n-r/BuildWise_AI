# BuildWise AI — Brand & Identity Assets

This directory contains the canonical master brand identity assets for the **BuildWise AI** platform.

---

## Asset Directory Overview

| File | Resolution | Format | Description / Usage |
| :--- | :---: | :---: | :--- |
| **`BuildWise_AI_with_title.png`** | 2172 × 724 | PNG (RGB) | Full horizontal banner with title and brandmark on white background. Mirrored at `docs/assets/hero.png` for documentation and presentations. |
| **`BuildWise_AI_with_title_transparent.png`** | 2172 × 724 | PNG (RGBA) | Horizontal title banner with transparent background for overlays and custom canvas renders. |
| **`BuildWise_logo_transparent.png`** | 1536 × 1024 | PNG (RGBA) | Master brandmark logo on transparent background. |
| **`BuildWise_logo_with_white_Background.png`** | 1536 × 1024 | PNG (RGB) | Master brandmark logo on clean white background. |
| **`BuildWise_logo_square.png`** | 512 × 512 | PNG (RGBA) | Centered 1:1 square crop with padding. Used in `AppHeader.tsx`, app navigation, and PWA icons. |
| **`BuildWise_logo_square_white.png`** | 512 × 512 | PNG (RGBA) | Inverted white monochrome square mark, optimized for dark-mode UI elements and dark browser tabs. |
| **`BuildWise_AI_intro_Gif.gif`** | 400 × 225 | GIF (Animated) | Animated brandmark intro asset used in the root `README.md`. |

---

## Derivative Deployments

These master assets are automatically consumed and mirrored in the following application locations:

- **Frontend Client (`frontend/public/`):**
  - `favicon.ico`: Multi-resolution (16×16, 32×32, 48×48) browser favicon.
  - `favicon.svg`: Adaptive SVG favicon dynamically switching between light and dark modes based on system preference.
  - `favicon.png`, `favicon-16x16.png`, `favicon-32x32.png`: High-DPI PNG favicons.
  - `apple-touch-icon.png`: 180×180 iOS home-screen icon.
  - `icon-192.png`, `icon-512.png`: PWA manifest web app icons.
  - `brand/`: Public static asset folder for direct web consumption.

- **Frontend Source (`frontend/src/assets/`):** only the sizes the app actually imports.
  - `BuildWise_logo_square_32.png`, `BuildWise_logo_square_96.png`: Lanczos derivatives of the 512 px master, for the marketing landing's brandmark, which is drawn at 26–30 CSS px. `frontend/src/landing/logo.ts` serves them as `1x`/`3x` through one shared `srcset`; the master is not used there because a Lighthouse run measured 114 KB of wasted image bytes against that element.
  - The full-size masters are **not** duplicated here: components reference `/brand/…` from `frontend/public/`, and the canonical files are this directory.

- **Backend PDF Engine (`backend/app/assets/brand/`):**
  - High-resolution vector/raster logo embedded into the executive summary header of generated ReportLab PDF reports.

- **Documentation (`docs/assets/hero.png`):**
  - Static banner asset for documentation and repository presentations.
