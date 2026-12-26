/**
 * Shared local-E2E authentication helper (never weakens production auth).
 *
 * - Normalizes loopback origin to `localhost` so Better-Auth cookies match
 *   `VITE_API_URL=http://localhost:8000` under `SameSite=Lax`.
 * - Creates a fresh disposable account via `/api/auth/sign-up/email`, marks it
 *   verified strictly inside the local SQLite database (`E2E_DB_PATH` or
 *   `backend/data/buildwise.db`), and signs in through the real `/sign-in` UI.
 */
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const DEFAULT_API_BASE = process.env.E2E_API_BASE || 'http://localhost:8000';
const DEFAULT_DB_PATH =
  process.env.E2E_DB_PATH || path.join(REPO_ROOT, 'backend', 'data', 'buildwise.db');

function resolvePython() {
  const candidates = [
    process.env.E2E_PYTHON,
    path.join(REPO_ROOT, 'backend', 'venv', 'Scripts', 'python.exe'),
    path.join(REPO_ROOT, 'backend', 'venv', 'bin', 'python'),
    'python3',
    'python',
  ].filter(Boolean);
  for (const c of candidates) {
    if (c.includes(path.sep)) {
      if (fs.existsSync(c)) return c;
    } else {
      return c;
    }
  }
  return 'python';
}

function normalizeLoopbackUrl(rawUrl) {
  return String(rawUrl || 'http://localhost:5173/app').replace(
    /^(https?:\/\/)127\.0\.0\.1(:|\/|$)/,
    '$1localhost$2'
  );
}

let cachedCreds = null;

async function ensureTestUser() {
  if (process.env.E2E_EMAIL && process.env.E2E_PASSWORD) {
    return { email: process.env.E2E_EMAIL, password: process.env.E2E_PASSWORD };
  }
  if (cachedCreds) return cachedCreds;

  const email = `e2e_${process.pid}_${Date.now()}@buildwise.test`;
  const password = `BwE2e!${Date.now()}Aa`;
  const apiBase = normalizeLoopbackUrl(DEFAULT_API_BASE).replace(/\/+$/, '');

  const resp = await fetch(`${apiBase}/api/auth/sign-up/email`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'E2E Runner', email, password }),
  });
  if (resp.status !== 200 && resp.status !== 201) {
    throw new Error(`E2E sign-up failed: HTTP ${resp.status} ${await resp.text()}`);
  }

  // Verify email strictly in the local SQLite database (no Brevo in local/CI E2E).
  const py = resolvePython();
  execFileSync(py, [
    '-c',
    [
      'import sqlite3, sys',
      'db_path, email = sys.argv[1], sys.argv[2]',
      'conn = sqlite3.connect(db_path, timeout=10.0)',
      'conn.execute(\'UPDATE "user" SET emailVerified = 1 WHERE LOWER(email) = LOWER(?)\', (email,))',
      'conn.commit()',
      'conn.close()',
    ].join('; '),
    DEFAULT_DB_PATH,
    email,
  ]);

  cachedCreds = { email, password };
  return cachedCreds;
}

/**
 * Navigate to `targetUrl`, authenticating through the real `/sign-in` form if
 * `ProtectedApp` redirects away from `/app`.
 */
async function gotoAuthenticated(page, rawTargetUrl, options = { waitUntil: 'networkidle2', timeout: 60000 }) {
  const targetUrl = normalizeLoopbackUrl(rawTargetUrl);
  const parsed = new URL(targetUrl);
  const creds = await ensureTestUser();

  await page.goto(targetUrl, options);
  // Give ProtectedApp a brief beat to finish its getSession() redirect if unauthenticated.
  await page
    .waitForFunction(
      () =>
        location.pathname.startsWith('/sign-in') ||
        Boolean(document.querySelector('button[aria-label="Reset the site analysis"]')),
      { timeout: 15000 }
    )
    .catch(() => {});

  if (page.url().includes('/sign-in')) {
    await page.waitForSelector('input[type="email"]', { timeout: 15000 });
    await page.type('input[type="email"]', creds.email);
    await page.type('input[type="password"]', creds.password);
    await page.click('button[type="submit"]');
    await page.waitForFunction(() => location.pathname.startsWith('/app'), { timeout: 20000 });
    if (parsed.search && !page.url().includes(parsed.search)) {
      await page.goto(targetUrl, options);
    }
  }
  return targetUrl;
}

module.exports = {
  normalizeLoopbackUrl,
  ensureTestUser,
  gotoAuthenticated,
};
