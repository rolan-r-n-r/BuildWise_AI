#!/usr/bin/env node
/**
 * sitemap.cjs — Single-source-of-truth sitemap generator & validator for BuildWise.
 *
 * Uses existing SEO config (frontend/index.html canonical, frontend/public/robots.txt,
 * and frontend/src/RouterRoot.tsx) with zero external dependencies.
 *
 * Usage:
 *   node scripts/sitemap.cjs --write [--out <path>]
 *   node scripts/sitemap.cjs --check [--out <path>]
 */

'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const FRONTEND_DIR = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..');
const DEFAULT_SITEMAP_PATH = path.join(FRONTEND_DIR, 'public', 'sitemap.xml');
const ROBOTS_PATH = path.join(FRONTEND_DIR, 'public', 'robots.txt');
const INDEX_HTML_PATH = path.join(FRONTEND_DIR, 'index.html');
const ROUTER_ROOT_PATH = path.join(FRONTEND_DIR, 'src', 'RouterRoot.tsx');

const CANONICAL_ORIGIN = 'https://buildwise-studio.vercel.app';
const SITEMAP_NS = 'http://www.sitemaps.org/schemas/sitemap/0.9';

// Hard-excluded route prefixes that must never enter sitemap.xml.
const FORBIDDEN_PREFIXES = [
  '/app',
  '/sign-in',
  '/sign-up',
  '/verify-email',
  '/forgot-password',
  '/reset-password',
  '/preview',
  '/api',
];

/**
 * Valid, publicly accessible, indexable routes.
 * Deliberately omits <priority> and <changefreq> (ignored by Google and easily misleading).
 * Each route's `sources` lists the repo-relative paths whose meaningful changes advance <lastmod>.
 */
const PUBLIC_ROUTES = [
  {
    path: '/',
    sources: [
      'frontend/src/landing',
      'frontend/index.html',
      'frontend/public/brand',
    ],
  },
];

function escapeXml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function unescapeXml(value) {
  return String(value)
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&amp;/g, '&');
}

function isValidIsoDate(dateStr) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return false;
  const [y, m, d] = dateStr.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

function normalizeRoutePath(routePath) {
  const raw = String(routePath || '').trim();
  if (!raw || raw === '/') return '/';
  const withLeading = raw.startsWith('/') ? raw : `/${raw}`;
  return withLeading.replace(/\/+$/, '') || '/';
}

function canonicalUrlFor(routePath, origin = CANONICAL_ORIGIN) {
  const norm = normalizeRoutePath(routePath);
  return `${origin}${norm === '/' ? '/' : norm}`;
}

function parseExistingLastmods(xml) {
  const map = new Map();
  if (!xml) return map;
  const blockRe = /<url>\s*([\s\S]*?)\s*<\/url>/g;
  let match;
  while ((match = blockRe.exec(xml)) !== null) {
    const locM = match[1].match(/<loc>\s*([^<]+?)\s*<\/loc>/);
    const modM = match[1].match(/<lastmod>\s*([^<]+?)\s*<\/lastmod>/);
    if (locM && modM) {
      map.set(unescapeXml(locM[1].trim()), unescapeXml(modM[1].trim()));
    }
  }
  return map;
}

function gitLastmodForSources(sources, repoRoot = REPO_ROOT) {
  if (!Array.isArray(sources) || sources.length === 0) return null;
  try {
    const out = execFileSync(
      'git',
      ['log', '-1', '--format=%cs', '--', ...sources],
      {
        cwd: repoRoot,
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
      }
    ).trim();
    return isValidIsoDate(out) ? out : null;
  } catch {
    return null;
  }
}

function parseRobotsDisallows(robotsText) {
  const disallows = [];
  let inStarGroup = false;
  for (const rawLine of String(robotsText || '').split(/\r?\n/)) {
    const line = rawLine.replace(/#.*$/, '').trim();
    if (!line) continue;
    const colonIdx = line.indexOf(':');
    if (colonIdx === -1) continue;
    const key = line.slice(0, colonIdx).trim().toLowerCase();
    const val = line.slice(colonIdx + 1).trim();
    if (key === 'user-agent') {
      inStarGroup = val === '*';
    } else if (key === 'disallow' && inStarGroup && val) {
      disallows.push(val);
    }
  }
  return disallows;
}

function isDisallowedByRobots(pathname, disallows) {
  for (const rule of disallows) {
    if (rule === '/') return true;
    if (rule.endsWith('/')) {
      if (pathname === rule.slice(0, -1) || pathname.startsWith(rule)) return true;
    } else if (pathname === rule || pathname.startsWith(`${rule}/`)) {
      return true;
    }
  }
  return false;
}

function extractIndexableRouterPaths(routerSource) {
  const paths = [];
  const callRe = /updateDocumentSEO\(\s*[\s\S]*?,\s*(true|false)\s*,\s*['"]([^'"]+)['"]\s*\)/g;
  let match;
  while ((match = callRe.exec(String(routerSource || ''))) !== null) {
    if (match[1] === 'true') {
      paths.push(normalizeRoutePath(match[2]));
    }
  }
  return [...new Set(paths)];
}

function buildSitemapXml({
  routes = PUBLIC_ROUTES,
  origin = CANONICAL_ORIGIN,
  existingXml = '',
  getLastmod = (sources) => gitLastmodForSources(sources),
} = {}) {
  const existingLastmods = parseExistingLastmods(existingXml);
  const seen = new Set();
  const entries = [];

  for (const route of routes) {
    const normPath = normalizeRoutePath(route.path);
    const loc = canonicalUrlFor(normPath, origin);
    if (seen.has(loc)) {
      throw new Error(`Duplicate public route configured: ${loc}`);
    }
    seen.add(loc);

    const lastmod =
      route.lastmod !== undefined
        ? route.lastmod
        : getLastmod(route.sources) || existingLastmods.get(loc) || null;

    if (lastmod !== null && !isValidIsoDate(lastmod)) {
      throw new Error(`Invalid lastmod date "${lastmod}" for route ${loc}`);
    }

    const lines = [
      '  <url>',
      `    <loc>${escapeXml(loc)}</loc>`,
      ...(lastmod ? [`    <lastmod>${escapeXml(lastmod)}</lastmod>`] : []),
      '  </url>',
    ];
    entries.push(lines.join('\n'));
  }

  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    `<urlset xmlns="${SITEMAP_NS}">`,
    ...entries,
    '</urlset>',
    '',
  ].join('\n');
}

function validateSitemapXml(xml, options = {}) {
  const origin = options.origin || CANONICAL_ORIGIN;
  const robotsText = options.robotsText ?? (fs.existsSync(ROBOTS_PATH) ? fs.readFileSync(ROBOTS_PATH, 'utf8') : '');
  const indexHtml = options.indexHtml ?? (fs.existsSync(INDEX_HTML_PATH) ? fs.readFileSync(INDEX_HTML_PATH, 'utf8') : '');
  const routerSource = options.routerSource ?? (fs.existsSync(ROUTER_ROOT_PATH) ? fs.readFileSync(ROUTER_ROOT_PATH, 'utf8') : '');
  const errors = [];

  if (typeof xml !== 'string' || !xml.trim()) {
    return { valid: false, errors: ['sitemap.xml is empty.'], urls: [] };
  }
  if (!xml.startsWith('<?xml version="1.0" encoding="UTF-8"?>')) {
    errors.push('Missing or invalid XML UTF-8 declaration.');
  }
  const urlsetMatch = xml.match(new RegExp(`<urlset\\s+xmlns="${SITEMAP_NS.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}"\\s*>([\\s\\S]*)</urlset>\\s*$`));
  if (!urlsetMatch) {
    errors.push(`Missing valid <urlset xmlns="${SITEMAP_NS}"> root element.`);
    return { valid: false, errors, urls: [] };
  }
  if (/<(?:priority|changefreq)\b/i.test(xml)) {
    errors.push('Sitemap must not include misleading <priority> or <changefreq> elements.');
  }

  const body = urlsetMatch[1];
  const remainder = body.replace(/<url>\s*[\s\S]*?\s*<\/url>/g, '').trim();
  if (remainder) {
    errors.push(`Unexpected content outside <url> elements: ${remainder.slice(0, 80)}`);
  }

  const disallows = parseRobotsDisallows(robotsText);
  const seen = new Set();
  const urls = [];
  const urlBlockRe = /<url>([\s\S]*?)<\/url>/g;
  let match;
  while ((match = urlBlockRe.exec(body)) !== null) {
    const inner = match[1];
    const locMatches = [...inner.matchAll(/<loc>([\s\S]*?)<\/loc>/g)];
    if (locMatches.length !== 1) {
      errors.push(`Each <url> must contain exactly one <loc> (found ${locMatches.length}).`);
      continue;
    }
    const rawLoc = locMatches[0][1].trim();
    if (/&(?!(?:amp|lt|gt|quot|apos);)/.test(rawLoc)) {
      errors.push(`Unescaped ampersand in <loc>: ${rawLoc}`);
    }
    const loc = unescapeXml(rawLoc);

    let parsed;
    try {
      parsed = new URL(loc);
    } catch {
      errors.push(`Invalid URL in <loc>: ${loc}`);
      continue;
    }
    if (parsed.origin !== origin) {
      errors.push(`Non-canonical origin in <loc> (expected ${origin}): ${loc}`);
    }
    if (parsed.search || parsed.hash) {
      errors.push(`<loc> must not contain query strings or fragments: ${loc}`);
    }
    if (/localhost|127\.0\.0\.1/i.test(parsed.hostname)) {
      errors.push(`Localhost URL forbidden in sitemap: ${loc}`);
    }
    const normPath = normalizeRoutePath(parsed.pathname);
    const expectedLoc = canonicalUrlFor(normPath, origin);
    if (loc !== expectedLoc) {
      errors.push(`Non-canonical path formatting in <loc> (expected ${expectedLoc}): ${loc}`);
    }
    if (seen.has(loc)) {
      errors.push(`Duplicate URL in sitemap: ${loc}`);
    }
    seen.add(loc);

    if (FORBIDDEN_PREFIXES.some((p) => normPath === p || normPath.startsWith(`${p}/`))) {
      errors.push(`Private/internal route forbidden in sitemap: ${loc}`);
    }
    if (isDisallowedByRobots(normPath, disallows)) {
      errors.push(`Route is disallowed in robots.txt: ${loc}`);
    }

    const modMatches = [...inner.matchAll(/<lastmod>([\s\S]*?)<\/lastmod>/g)];
    if (modMatches.length > 1) {
      errors.push(`Each <url> may contain at most one <lastmod>: ${loc}`);
    } else if (modMatches.length === 1) {
      const mod = modMatches[0][1].trim();
      if (!isValidIsoDate(mod)) {
        errors.push(`Invalid ISO date in <lastmod> for ${loc}: ${mod}`);
      }
    }

    const unexpectedInner = inner
      .replace(/<loc>[\s\S]*?<\/loc>/g, '')
      .replace(/<lastmod>[\s\S]*?<\/lastmod>/g, '')
      .trim();
    if (unexpectedInner) {
      errors.push(`Unexpected tag/content inside <url> for ${loc}: ${unexpectedInner.slice(0, 80)}`);
    }
    urls.push(loc);
  }

  if (urls.length === 0) {
    errors.push('Sitemap must contain at least one public URL.');
  }

  if (robotsText) {
    const expectedSitemapLine = `Sitemap: ${origin}/sitemap.xml`;
    if (!robotsText.split(/\r?\n/).some((line) => line.trim() === expectedSitemapLine)) {
      errors.push(`robots.txt missing exact directive: ${expectedSitemapLine}`);
    }
    if (isDisallowedByRobots('/', disallows)) {
      errors.push('robots.txt blocks the public root route (/).');
    }
  }

  if (indexHtml) {
    const canonicalMatch = indexHtml.match(/<link\s+rel="canonical"\s+href="([^"]+)"/i);
    if (!canonicalMatch || canonicalMatch[1] !== `${origin}/`) {
      errors.push(`index.html canonical link must be "${origin}/".`);
    }
  }

  if (routerSource) {
    const indexablePaths = extractIndexableRouterPaths(routerSource);
    for (const p of indexablePaths) {
      const expected = canonicalUrlFor(p, origin);
      if (!seen.has(expected)) {
        errors.push(`Indexable RouterRoot.tsx route missing from sitemap: ${expected}`);
      }
    }
  }

  return { valid: errors.length === 0, errors, urls };
}

function writeAndValidateSitemap({
  outPath = DEFAULT_SITEMAP_PATH,
  referencePath = DEFAULT_SITEMAP_PATH,
  routes = PUBLIC_ROUTES,
} = {}) {
  const existingXml = fs.existsSync(outPath)
    ? fs.readFileSync(outPath, 'utf8')
    : fs.existsSync(referencePath)
      ? fs.readFileSync(referencePath, 'utf8')
      : '';
  const xml = buildSitemapXml({ routes, existingXml });
  const result = validateSitemapXml(xml);
  if (!result.valid) {
    throw new Error(`Sitemap validation failed:\n- ${result.errors.join('\n- ')}`);
  }
  const previous = fs.existsSync(outPath) ? fs.readFileSync(outPath, 'utf8') : null;
  const changed = previous !== xml;
  if (changed) {
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, xml, 'utf8');
  }
  return { changed, outPath, urls: result.urls, xml };
}

function parseArgs(argv) {
  let mode = 'check';
  let outPath = DEFAULT_SITEMAP_PATH;
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--write') mode = 'write';
    else if (arg === '--check') mode = 'check';
    else if (arg === '--out' && argv[i + 1]) {
      outPath = path.resolve(argv[i + 1]);
      i += 1;
    }
  }
  return { mode, outPath };
}

if (require.main === module) {
  const { mode, outPath } = parseArgs(process.argv.slice(2));
  try {
    if (mode === 'write') {
      const res = writeAndValidateSitemap({ outPath });
      console.log(
        `sitemap: ${res.changed ? 'UPDATED' : 'UNCHANGED'} ${path.relative(REPO_ROOT, res.outPath)} (${res.urls.length} URL(s))`
      );
    } else {
      if (!fs.existsSync(outPath)) {
        throw new Error(`Sitemap file not found: ${outPath}`);
      }
      const xml = fs.readFileSync(outPath, 'utf8');
      const res = validateSitemapXml(xml);
      if (!res.valid) {
        console.error('sitemap: VALIDATION FAILED');
        for (const err of res.errors) console.error(`  - ${err}`);
        process.exit(1);
      }
      console.log(`sitemap: PASS ${path.relative(REPO_ROOT, outPath)} (${res.urls.length} URL(s))`);
    }
  } catch (err) {
    console.error(`sitemap: ERROR ${err.message}`);
    process.exit(1);
  }
}

module.exports = {
  CANONICAL_ORIGIN,
  PUBLIC_ROUTES,
  buildSitemapXml,
  validateSitemapXml,
  writeAndValidateSitemap,
  parseRobotsDisallows,
  isDisallowedByRobots,
  extractIndexableRouterPaths,
  isValidIsoDate,
  DEFAULT_SITEMAP_PATH,
};
