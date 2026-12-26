/**
 * sessionPrefs.ts — sessionStorage-backed session preferences.
 * =====================================================================
 * Session-scoped UI state (cleared when the browser session ends), unlike
 * the localStorage-persisted coach marks in design/primitives.tsx.
 * All access is fail-safe: private-mode or blocked storage degrades to
 * in-memory behavior only.
 */

const ASSISTED_NOTICE_KEY = 'bw.assisted.continue';

/** True while this browser session has dismissed the ASSISTED notice. */
export function isAssistedNoticeSessionDismissed(): boolean {
  try {
    return window.sessionStorage.getItem(ASSISTED_NOTICE_KEY) === '1';
  } catch {
    return false;
  }
}

/** Dismiss the ASSISTED notice for the rest of this browser session. */
export function dismissAssistedNoticeForSession(): void {
  try {
    window.sessionStorage.setItem(ASSISTED_NOTICE_KEY, '1');
  } catch {
    /* storage unavailable — in-memory dismissal only */
  }
}

/** Read active or preferred UI theme ('light' | 'dark'), safely guarding SSR/storage. */
export function readInitialTheme(): 'light' | 'dark' {
  if (typeof window === 'undefined') return 'light';
  try {
    const saved = localStorage.getItem('bw-theme');
    if (saved === 'dark' || saved === 'light') return saved;
  } catch {
    /* storage unavailable */
  }
  if (document.documentElement.getAttribute('data-theme') === 'dark') return 'dark';
  if (document.documentElement.classList.contains('dark')) return 'dark';
  if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    return 'dark';
  }
  return 'light';
}
