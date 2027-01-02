/**
 * svgSanitize.ts — blueprint SVG sanitizer + ghost-overlay invariant gate.
 * ========================================================================
 * Extracted from BlueprintViewer so the ghost overlay contract is a pure,
 * testable rule rather than an inline expression:
 *
 *   GHOST OVERLAY CONTRACT — the F0 anchor core is already drawn on every
 *   sheet, so the ghost (upper-floor core collapse) overlay is meaningless on
 *   the ground floor. It is injected ONLY when `safeFloorIndex > 0` AND the
 *   user toggled it on. Both directions hold: ON at F0 renders false, OFF at
 *   F1+ renders false.
 */

import { MOTION } from '../../design/tokens';
import {
  BLUEPRINT_PHASE_DELAY_MS,
  BLUEPRINT_PHASE_DURATION_MS,
  BLUEPRINT_REVEAL_PHASES,
} from './blueprintReveal';

/** The gate. True only when the toggle is on AND an upper floor is active. */
export function isGhostOverlayVisible(showGhostOverlay: boolean, safeFloorIndex: number): boolean {
  return Boolean(showGhostOverlay) && safeFloorIndex > 0;
}

/** The `!important` override pair. Hidden is the default and the safe state. */
const GHOST_CSS_VISIBLE = '.ghost-core-overlay { display: block !important; opacity: 1 !important; }';
const GHOST_CSS_HIDDEN =
  '.ghost-core-overlay { display: none !important; opacity: 0 !important; visibility: hidden !important; }';

/**
 * Flip the ghost overlay on a sheet that is ALREADY injected, in place.
 *
 * The sanitized document carries both facts the contract is about — the rule
 * inside its injected `<style>` and the `data-ghost-overlay` attribute on the
 * `<svg>` — so a toggle never needs to re-parse or re-insert the sheet. Rewriting
 * those two nodes is two DOM writes; the React re-render that a state change
 * causes passes the SAME html string to `dangerouslySetInnerHTML`, which React
 * skips, so the patch stands. The sanitizer contract is unchanged: a fresh sheet,
 * and the print copy, are still produced by `sanitizeBlueprintSvg`.
 *
 * Returns false when the sheet is not in the DOM (nothing to flip), which lets
 * the caller fall back to re-injecting.
 */
export function patchGhostOverlayDom(root: ParentNode | null, ghostVisible: boolean): boolean {
  if (!root) return false;
  const svg = root.querySelector('svg');
  if (!svg) return false;
  const style = root.querySelector('style');
  if (!style) return false;
  const current = style.textContent || '';
  const from = ghostVisible ? GHOST_CSS_HIDDEN : GHOST_CSS_VISIBLE;
  const to = ghostVisible ? GHOST_CSS_VISIBLE : GHOST_CSS_HIDDEN;
  // Verify BEFORE writing either node: a partial patch (attribute flipped, rule
  // unchanged) would leave the overlay desynced from its own provenance flag,
  // which is the one thing the ghost contract forbids.
  if (!current.includes(from)) return false;
  style.textContent = current.replace(from, to);
  svg.setAttribute('data-ghost-overlay', ghostVisible ? 'true' : 'false');
  return true;
}

/**
 * Last sanitize result per ghost state, keyed by the SOURCE SVG IDENTITY.
 *
 * This function is pure, but its callers could only remember one result, so
 * every press of the ghost toggle re-parsed and re-injected a multi-hundred-node
 * sheet — the largest long task measured on that surface (191 ms at 4× CPU
 * throttle, ~48 ms at 1×) for an output it had already computed. Two sheets can
 * alternate forever (ghost on / ghost off), so two entries is exactly the bound.
 *
 * Identity, not a content hash: any different sheet — a regeneration, another
 * floor, a theme swap — misses the cache outright and REPLACES the map, so a
 * stale sheet can never be served. The cache is module-level because the function
 * is shared by every viewer instance and the key is the input itself.
 */
const sanitizeMemo: { svg: string | null; byGhost: Map<boolean, string> } = {
  svg: null,
  byGhost: new Map(),
};

/**
 * Strips scripts and inline handlers from a server-authored blueprint sheet,
 * then injects the fit + ghost-overlay styling and the `data-ghost-overlay`
 * provenance flag that mirrors `ghostVisible`.
 */
export function sanitizeBlueprintSvg(
  activeSvg: string | null | undefined,
  ghostVisible: boolean
): string {
  if (activeSvg && activeSvg === sanitizeMemo.svg) {
    const hit = sanitizeMemo.byGhost.get(ghostVisible);
    if (hit !== undefined) return hit;
  } else if (sanitizeMemo.svg !== activeSvg) {
    sanitizeMemo.svg = activeSvg ?? null;
    sanitizeMemo.byGhost = new Map();
  }
  const result = sanitizeBlueprintSvgUncached(activeSvg, ghostVisible);
  if (activeSvg) sanitizeMemo.byGhost.set(ghostVisible, result);
  return result;
}

function sanitizeCssText(css: string): string {
  const lowered = css.toLowerCase();
  if (
    lowered.includes('javascript:') ||
    lowered.includes('vbscript:') ||
    lowered.includes('expression(') ||
    lowered.includes('@import')
  ) {
    // Strip dangerous CSS directives/protocols line-by-line rather than passing executable payloads
    return css
      .split(/\r?\n/)
      .filter((line) => {
        const l = line.toLowerCase();
        return (
          !l.includes('javascript:') &&
          !l.includes('vbscript:') &&
          !l.includes('expression(') &&
          !l.includes('@import') &&
          !/url\s*\(\s*['"]?\s*(?!#)/i.test(l)
        );
      })
      .join('\n');
  }
  return css.replace(/url\s*\(\s*['"]?\s*(?!#)[^)]*\)/gi, 'none');
}

const ALLOWED_SVG_TAGS = new Map<string, string>(
  [
    'svg',
    'g',
    'rect',
    'circle',
    'ellipse',
    'line',
    'polyline',
    'polygon',
    'path',
    'text',
    'tspan',
    'defs',
    'pattern',
    'marker',
    'clipPath',
    'linearGradient',
    'radialGradient',
    'stop',
    'style',
    'title',
    'desc',
    'symbol',
    'use',
  ].map((t) => [t.toLowerCase(), t])
);

const DROP_SUBTREE_TAGS = new Set([
  'script',
  'foreignobject',
  'iframe',
  'object',
  'embed',
  'applet',
  'audio',
  'video',
  'canvas',
  'form',
  'input',
  'textarea',
  'button',
  'a',
  'animate',
  'animatemotion',
  'animatetransform',
  'set',
  'mpath',
  'image',
  'handler',
  'listener',
]);

const ALLOWED_SVG_ATTRS = new Set([
  'id',
  'class',
  'xmlns',
  'viewbox',
  'width',
  'height',
  'preserveaspectratio',
  'x',
  'y',
  'x1',
  'y1',
  'x2',
  'y2',
  'cx',
  'cy',
  'r',
  'rx',
  'ry',
  'd',
  'points',
  'transform',
  'fill',
  'fill-opacity',
  'fill-rule',
  'stroke',
  'stroke-width',
  'stroke-opacity',
  'stroke-dasharray',
  'stroke-dashoffset',
  'stroke-linecap',
  'stroke-linejoin',
  'stroke-miterlimit',
  'opacity',
  'display',
  'visibility',
  'font-family',
  'font-size',
  'font-weight',
  'font-style',
  'letter-spacing',
  'word-spacing',
  'text-anchor',
  'text-decoration',
  'dominant-baseline',
  'alignment-baseline',
  'dx',
  'dy',
  'patternunits',
  'patterntransform',
  'patterncontentunits',
  'markerwidth',
  'markerheight',
  'refx',
  'refy',
  'orient',
  'markerunits',
  'marker-end',
  'marker-start',
  'marker-mid',
  'clip-path',
  'clippathunits',
  'clip-rule',
  'offset',
  'stop-color',
  'stop-opacity',
  'gradientunits',
  'gradienttransform',
  'spreadmethod',
  'fx',
  'fy',
  'style',
  'role',
  'tabindex',
  'aria-label',
  'aria-hidden',
  'aria-labelledby',
  'aria-describedby',
  'href',
  'xlink:href',
  'vector-effect',
  'pointer-events',
  'shape-rendering',
  'dominant-baseline',
  'xml:space',
]);

const LOCAL_FRAGMENT_RE = /^#[A-Za-z_][A-Za-z0-9_.:-]*$/;
const DANGEROUS_VALUE_RE = /(?:javascript|vbscript|data\s*:\s*text\/html|data\s*:\s*image\/svg\+xml)/i;

function stripControlChars(input: string): string {
  let out = '';
  for (let i = 0; i < input.length; i++) {
    const code = input.charCodeAt(i);
    if ((code >= 0x20 && code !== 0x7f)) {
      out += input[i];
    }
  }
  return out;
}

function isAttributeAllowed(rawName: string, rawValue: string): string | null {
  const name = rawName.trim();
  const lower = name.toLowerCase();
  // Block ALL event handlers (including obfuscated whitespace) & unknown XMLNS bindings
  if (!name || /^on/i.test(lower) || /^xmlns:(?!xlink$)/i.test(lower)) {
    return null;
  }
  const isDataAttr = /^data-[a-z0-9-]+$/i.test(lower);
  if (!isDataAttr && !ALLOWED_SVG_ATTRS.has(lower)) {
    return null;
  }

  const val = stripControlChars(rawValue).trim();
  if (DANGEROUS_VALUE_RE.test(val)) {
    return null;
  }

  if (lower === 'href' || lower === 'xlink:href') {
    // Only local #fragment references (never external URLs, //, or data URIs)
    return LOCAL_FRAGMENT_RE.test(val) ? val : null;
  }

  if (lower === 'style') {
    const cleanStyle = sanitizeCssText(val);
    return cleanStyle.trim() ? cleanStyle : null;
  }

  // Presentation attrs referencing url(...) must only reference local #id defs
  if (/url\s*\(/i.test(val)) {
    const stripped = val.replace(/url\s*\(\s*['"]?\s*(?!#)[^)]*\)/gi, 'none');
    if (!stripped || stripped === 'none') return null;
    return stripped;
  }

  return rawValue;
}

function escapeXmlAttr(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function escapeXmlText(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function buildInjectedStyleCss(ghostVisible: boolean): string {
  const phaseDelayCss = BLUEPRINT_REVEAL_PHASES.map(
    (phase) =>
      `        [data-bw-reveal="run"] [data-bw-phase]:not([data-bw-phase="sheet"])[data-bw-phase="${phase}"] { animation-delay: ${BLUEPRINT_PHASE_DELAY_MS[phase]}ms; }`
  ).join('\n');

  return `
        ${ghostVisible ? GHOST_CSS_VISIBLE : GHOST_CSS_HIDDEN}
        .bw-sheet-fit { max-width: 100%; max-height: 100%; width: auto; height: auto; }
        /* Fit Width: the viewport width becomes the sheet width and the top of
           the sheet (the plan) starts at the top of the viewer. The viewer pans
           vertically over the rest. data-bw-view is set by the viewer only;
           a static export carries no such attribute and stays a full sheet. */
        svg[data-bw-view="width"] {
          position: absolute;
          top: 0;
          left: 50%;
          width: 100%;
          height: auto;
          max-width: none;
          max-height: none;
          transform: translateX(-50%);
          transform-origin: top center;
        }
        .bw-room-fill { transition: fill-opacity ${MOTION.duration.popover}ms ${MOTION.ease.out}; }
        svg[data-room-focus="on"] .bw-room-fill { fill-opacity: 0.04 !important; }
        svg[data-room-focus="on"] .bw-room-fill.bw-room-selected { fill-opacity: 0.42 !important; }
        .bw-opening-tag.bw-opening-highlighted { stroke: var(--accent) !important; stroke-width: 2.2 !important; fill-opacity: 1 !important; }
        .bw-opening-tag.bw-opening-highlighted[data-bw-highlighted="ERROR"] { stroke: var(--semantic-red) !important; }
        .bw-opening-tag.bw-opening-highlighted[data-bw-highlighted="WARNING"] { stroke: var(--semantic-amber) !important; }
        .bw-opening-tag.bw-opening-highlighted[data-bw-highlighted="PASS"] { stroke: var(--semantic-green) !important; }
        [data-bw-reveal="run"] [data-bw-phase]:not([data-bw-phase="sheet"]) {
          opacity: 0;
          animation: bwSheetPhaseIn ${BLUEPRINT_PHASE_DURATION_MS}ms ${MOTION.ease.spatial} both;
        }
${phaseDelayCss}
        @keyframes bwSheetPhaseIn { from { opacity: 0; } to { opacity: 1; } }
        @media (prefers-reduced-motion: reduce) {
          .bw-room-fill { transition: none; }
          [data-bw-reveal="run"] [data-bw-phase] { opacity: 1; animation: none; }
        }
      `;
}

/** Browser DOMParser-based allowlist sanitization (primary path in DOM runtimes). */
function sanitizeSvgWithDomParser(rawSvg: string, ghostVisible: boolean): string | null {
  if (typeof DOMParser === 'undefined' || typeof XMLSerializer === 'undefined') {
    return null;
  }
  const parser = new DOMParser();
  const doc = parser.parseFromString(rawSvg, 'image/svg+xml');
  if (doc.querySelector('parsererror')) {
    return null;
  }
  const root = doc.documentElement;
  if (!root || root.localName.toLowerCase() !== 'svg') {
    return null;
  }

  const walk = (el: Element): void => {
    const children = Array.from(el.children);
    for (const child of children) {
      const lowerTag = child.localName.toLowerCase();
      if (DROP_SUBTREE_TAGS.has(lowerTag) || !ALLOWED_SVG_TAGS.has(lowerTag)) {
        child.remove();
        continue;
      }
      if (lowerTag === 'style') {
        child.textContent = sanitizeCssText(child.textContent || '');
      }
      // Filter attributes against allowlist
      for (const attr of Array.from(child.attributes)) {
        const cleanVal = isAttributeAllowed(attr.name, attr.value);
        if (cleanVal === null) {
          child.removeAttribute(attr.name);
        } else if (cleanVal !== attr.value) {
          child.setAttribute(attr.name, cleanVal);
        }
      }
      walk(child);
    }
  };

  for (const attr of Array.from(root.attributes)) {
    const cleanVal = isAttributeAllowed(attr.name, attr.value);
    if (cleanVal === null) {
      root.removeAttribute(attr.name);
    } else if (cleanVal !== attr.value) {
      root.setAttribute(attr.name, cleanVal);
    }
  }
  walk(root);

  const existingClass = root.getAttribute('class') || '';
  if (!existingClass.split(/\s+/).includes('bw-sheet-fit')) {
    root.setAttribute('class', existingClass ? `${existingClass} bw-sheet-fit` : 'bw-sheet-fit');
  }
  root.setAttribute('data-ghost-overlay', ghostVisible ? 'true' : 'false');

  const styleEl = doc.createElementNS('http://www.w3.org/2000/svg', 'style');
  styleEl.textContent = buildInjectedStyleCss(ghostVisible);
  root.insertBefore(styleEl, root.firstChild);

  return new XMLSerializer().serializeToString(root);
}

/** Pure TypeScript XML/SVG tokenizer allowlist fallback (used in Node/SSR or loose fragments). */
function sanitizeSvgTokenTree(rawSvg: string, ghostVisible: boolean): string {
  const tokenRe = /<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>|<\/?[A-Za-z][A-Za-z0-9:-]*(?:\s+[^<>]*)?\/?>|[^<]+/g;
  const attrRe = /([A-Za-z_:][A-Za-z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;

  const dropStack: string[] = [];
  const openStack: string[] = [];
  const out: string[] = [];
  let inStyle = false;
  let injectedStyle = false;
  const styleCss = `<style>${buildInjectedStyleCss(ghostVisible)}</style>`;

  let match: RegExpExecArray | null;
  while ((match = tokenRe.exec(rawSvg)) !== null) {
    const tok = match[0];
    if (tok.startsWith('<!--') || tok.startsWith('<?')) {
      continue;
    }
    if (tok.startsWith('<![CDATA[')) {
      if (dropStack.length === 0) {
        const inner = tok.slice(9, -3);
        out.push(inStyle ? sanitizeCssText(inner) : escapeXmlText(inner));
      }
      continue;
    }
    if (!tok.startsWith('<')) {
      if (dropStack.length === 0) {
        out.push(inStyle ? sanitizeCssText(tok) : escapeXmlText(tok));
      }
      continue;
    }

    const isClosing = tok.startsWith('</');
    const isSelfClosing = tok.endsWith('/>');
    const nameMatch = /^<\/?([A-Za-z][A-Za-z0-9:-]*)/.exec(tok);
    if (!nameMatch) continue;
    const rawTag = nameMatch[1];
    const lowerTag = rawTag.toLowerCase();

    if (isClosing) {
      if (dropStack.length > 0) {
        if (dropStack[dropStack.length - 1] === lowerTag) {
          dropStack.pop();
        }
        continue;
      }
      const canonical = ALLOWED_SVG_TAGS.get(lowerTag);
      if (canonical && openStack[openStack.length - 1] === canonical) {
        openStack.pop();
        if (canonical === 'style') inStyle = false;
        out.push(`</${canonical}>`);
      }
      continue;
    }

    if (dropStack.length > 0) {
      if (!isSelfClosing) dropStack.push(lowerTag);
      continue;
    }

    const canonical = ALLOWED_SVG_TAGS.get(lowerTag);
    if (DROP_SUBTREE_TAGS.has(lowerTag) || !canonical) {
      if (!isSelfClosing) dropStack.push(lowerTag);
      continue;
    }

    const attrPart = tok.slice(nameMatch[0].length, isSelfClosing ? -2 : -1);
    const attrs: Array<[string, string]> = [];
    let aMatch: RegExpExecArray | null;
    attrRe.lastIndex = 0;
    while ((aMatch = attrRe.exec(attrPart)) !== null) {
      const aName = aMatch[1];
      const aVal = aMatch[2] ?? aMatch[3] ?? aMatch[4] ?? '';
      const cleanVal = isAttributeAllowed(aName, aVal);
      if (cleanVal !== null) {
        attrs.push([aName, cleanVal]);
      }
    }

    if (canonical === 'svg') {
      const idxClass = attrs.findIndex(([k]) => k.toLowerCase() === 'class');
      if (idxClass >= 0) {
        if (!attrs[idxClass][1].split(/\s+/).includes('bw-sheet-fit')) {
          attrs[idxClass][1] = `${attrs[idxClass][1]} bw-sheet-fit`.trim();
        }
      } else {
        attrs.push(['class', 'bw-sheet-fit']);
      }
      const idxGhost = attrs.findIndex(([k]) => k.toLowerCase() === 'data-ghost-overlay');
      if (idxGhost >= 0) {
        attrs[idxGhost][1] = ghostVisible ? 'true' : 'false';
      } else {
        attrs.push(['data-ghost-overlay', ghostVisible ? 'true' : 'false']);
      }
    }

    const attrStr = attrs.map(([k, v]) => ` ${k}="${escapeXmlAttr(v)}"`).join('');
    out.push(`<${canonical}${attrStr}${isSelfClosing ? '/>' : '>'}`);
    if (!isSelfClosing) {
      openStack.push(canonical);
      if (canonical === 'style') inStyle = true;
      if (canonical === 'svg' && !injectedStyle) {
        injectedStyle = true;
        out.push(styleCss);
      }
    }
  }

  while (openStack.length > 0) {
    out.push(`</${openStack.pop()}>`);
  }
  return out.join('');
}

function sanitizeBlueprintSvgUncached(
  activeSvg: string | null | undefined,
  ghostVisible: boolean
): string {
  if (!activeSvg) return '';
  const domResult = sanitizeSvgWithDomParser(activeSvg, ghostVisible);
  if (domResult !== null) {
    return domResult;
  }
  return sanitizeSvgTokenTree(activeSvg, ghostVisible);
}
