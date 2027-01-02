#!/usr/bin/env node
/**
 * test_sitemap.cjs — Regression tests for BuildWise automatic sitemap generation & validation.
 */

'use strict';

const fs = require('node:fs');
const {
  CANONICAL_ORIGIN,
  DEFAULT_SITEMAP_PATH,
  buildSitemapXml,
  validateSitemapXml,
  extractIndexableRouterPaths,
} = require('./sitemap.cjs');

let passed = 0;
let failed = 0;

function check(cond, name, detail = '') {
  if (cond) {
    console.log(`  ok   ${name}`);
    passed += 1;
  } else {
    console.error(`  FAIL ${name}${detail ? ` — ${detail}` : ''}`);
    failed += 1;
  }
}

console.log('\n[1] Repository sitemap.xml passes full SEO & route-parity validation');
const repoXml = fs.readFileSync(DEFAULT_SITEMAP_PATH, 'utf8');
const repoResult = validateSitemapXml(repoXml);
check(repoResult.valid, 'frontend/public/sitemap.xml is valid', repoResult.errors.join('; '));
check(repoResult.urls.includes(`${CANONICAL_ORIGIN}/`), 'includes canonical production root URL');
check(repoResult.urls.length === 1, 'contains only the canonical public route', `got ${repoResult.urls.join(', ')}`);
check(!/<priority>|<changefreq>/i.test(repoXml), 'omits misleading <priority> and <changefreq>');

console.log('\n[2] Deterministic generation & shallow-clone lastmod preservation');
const gen1 = buildSitemapXml({
  routes: [{ path: '/', sources: ['nonexistent/path'] }],
  existingXml: repoXml,
  getLastmod: () => null,
});
const gen2 = buildSitemapXml({
  routes: [{ path: '/', sources: ['nonexistent/path'] }],
  existingXml: repoXml,
  getLastmod: () => null,
});
check(gen1 === gen2, 'generation is byte-identical across runs');
const normalizedRepoXml = repoXml.replace(/\r\n/g, '\n');
check(gen1 === normalizedRepoXml, 'preserves existing lastmod when git history lacks source commit');

console.log('\n[3] Rejects invalid, duplicate, non-canonical, and private URLs');
const baseOpts = {
  robotsText: `User-agent: *\nAllow: /\nDisallow: /app\nDisallow: /sign-in\nSitemap: ${CANONICAL_ORIGIN}/sitemap.xml\n`,
  indexHtml: `<link rel="canonical" href="${CANONICAL_ORIGIN}/" />`,
  routerSource: `updateDocumentSEO('Home', true, '/');`,
};

const makeXml = (body) =>
  `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${body}\n</urlset>\n`;

check(
  !validateSitemapXml(makeXml(`<url><loc>http://localhost:5173/</loc></url>`), baseOpts).valid,
  'rejects localhost origin'
);
check(
  !validateSitemapXml(makeXml(`<url><loc>https://buildwise-preview-abc.vercel.app/</loc></url>`), baseOpts).valid,
  'rejects preview vercel.app subdomain'
);
check(
  !validateSitemapXml(makeXml(`<url><loc>${CANONICAL_ORIGIN}/?utm=1</loc></url>`), baseOpts).valid,
  'rejects query-string URL'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc></url>\n<url><loc>${CANONICAL_ORIGIN}/</loc></url>`),
    baseOpts
  ).valid,
  'rejects duplicate URLs'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc></url>\n<url><loc>${CANONICAL_ORIGIN}/app</loc></url>`),
    baseOpts
  ).valid,
  'rejects protected /app route'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc></url>\n<url><loc>${CANONICAL_ORIGIN}/sign-in</loc></url>`),
    baseOpts
  ).valid,
  'rejects disallowed /sign-in route'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc></url>\n<url><loc>${CANONICAL_ORIGIN}/api/health</loc></url>`),
    baseOpts
  ).valid,
  'rejects /api endpoint'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc><lastmod>2026-02-30</lastmod></url>`),
    baseOpts
  ).valid,
  'rejects impossible calendar lastmod date'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc><priority>1.0</priority></url>`),
    baseOpts
  ).valid,
  'rejects misleading <priority> tag'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc></url>`),
    { ...baseOpts, routerSource: `updateDocumentSEO('Home', true, '/');\nupdateDocumentSEO('About', true, '/about');` }
  ).valid,
  'detects indexable RouterRoot.tsx route missing from sitemap'
);
check(
  !validateSitemapXml(
    makeXml(`<url><loc>${CANONICAL_ORIGIN}/</loc></url>`),
    { ...baseOpts, robotsText: `User-agent: *\nDisallow: /\nSitemap: ${CANONICAL_ORIGIN}/sitemap.xml\n` }
  ).valid,
  'rejects robots.txt blocking root route'
);
check(
  !validateSitemapXml(makeXml(`<url><loc>${CANONICAL_ORIGIN}/&bad</loc></url>`), baseOpts).valid,
  'rejects unescaped ampersand in XML'
);

console.log('\n[4] RouterRoot.tsx indexable route extraction');
const routerPaths = extractIndexableRouterPaths(
  fs.readFileSync(require('node:path').resolve(__dirname, '../src/RouterRoot.tsx'), 'utf8')
);
check(
  routerPaths.length === 1 && routerPaths[0] === '/',
  'extracts only "/" as indexable from RouterRoot.tsx',
  `got ${JSON.stringify(routerPaths)}`
);

console.log(`\n=== Sitemap test result: ${passed} passed, ${failed} failed ===`);
if (failed > 0) process.exit(1);
