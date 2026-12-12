/**
 * landing/theme.ts — BuildWise AI marketing-site tokens.
 * Mirrors the macOS-premium language of the app (design/tokens.ts) at
 * display scale: porcelain ground, ink, one accent, Apple easing curves.
 *
 * Two rules hold this file together:
 *
 *  1. ELEVATION IS A VOCABULARY, NOT A DECISION. Every shadow here is one of
 *     the three elevations declared once in index.css (--bw-shadow-1/2/3) plus
 *     the window shell. A marketing page that invents a shadow per surface
 *     ends up with five subtly different depths, which the eye reads as five
 *     different materials.
 *  2. THE ACCENT IS ONE COLOUR. --bw-accent with a single deeper stop
 *     (--bw-accent-deep) for the headline; no second hue, no light-blue
 *     partner hue competing with it.
 *
 * All values are landing-local; nothing here overrides the app's tokens.
 */

export const LANDING = {
  color: {
    porcelain1: '#F6F5F1',
    porcelain2: '#F0F0EC',
    ink: '#17191D',
    slate: '#5B6068',
    slateSoft: '#636870',
    accent: '#2257D6',
    accentDeep: '#1B49B8',
    green: '#2A7B52',
    amber: '#854D00',
    white: '#FFFFFF',
  },
  /** Material recipes (strings are consumed inline for single-use surfaces) */
  glass: {
    blur: 'blur(12px) saturate(120%)',
    blurDeep: 'blur(12px) saturate(120%)',
    fill: 'rgba(255, 255, 255, 0.80)',
    fillStrong: 'rgba(255, 255, 255, 0.92)',
    hairline: 'var(--bw-line)',
    topLight: 'inset 0 1px 0 rgba(255, 255, 255, 0.65)',
  },
  shadow: {
    /** Resting card (--bw-shadow-1) */
    card: 'var(--bw-shadow-1)',
    /** Floating element: nav pill, mockup shell (--bw-shadow-2) */
    float: 'var(--bw-shadow-2)',
    /** Window shell: contact ring + clean drop (--bw-shadow-window) */
    window: 'var(--bw-shadow-window)',
    /** Solid dark CTA: crisp structural drop */
    dark: '0 1px 2px rgba(23, 25, 29, 0.16), 0 4px 12px -4px rgba(23, 25, 29, 0.22)',
  },
  radius: {
    /** Window corner (index.css --bw-radius-window) */
    window: 14,
    /** Panel inside a window (--bw-radius-panel) */
    panel: 12,
    card: 12,
    pill: 9,
  },
  type: {
    hero: 'clamp(2.2rem, 4.8vw, 4.1rem)',
    sectionTitle: 'clamp(1.6rem, 2.8vw, 2.35rem)',
    trackingHero: '-0.03em',
    trackingEyebrow: '0.12em',
  },
} as const;

/** Display stack used across the landing (IBM Plex Sans + Inter). */
export const FONT_DISPLAY =
  "'IBM Plex Sans', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
