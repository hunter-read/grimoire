/**
 * Keep a rendered Mermaid diagram to drawing before it reaches the page.
 *
 * Mermaid 13 no longer sanitises its output (v12 ran DOMPurify), and wiki
 * diagrams are written by one campaign member and shown to the others. So the
 * SVG is parsed once and passed through an allow-list: the SVG elements and
 * attributes Mermaid draws with, nothing else. The caller mounts the nodes
 * this returns, rather than serialising them for a second parse that could
 * read them differently (mutation XSS).
 */

const SVG_NS = 'http://www.w3.org/2000/svg'

// What Mermaid 13 draws with, across every diagram type
// (`mermaid.real.test.ts` checks a render of each passes through unchanged),
// plus the defs it could reasonably reach for. No `foreignObject`, `image`,
// `script`, `style`, animation or filter elements: Mermaid draws none of them.
const ELEMENTS = new Set([
  'svg',
  'g',
  'path',
  'rect',
  'circle',
  'ellipse',
  'line',
  'polyline',
  'polygon',
  'text',
  'tspan',
  'textPath',
  'a',
  'title',
  'desc',
  'defs',
  'linearGradient',
  'radialGradient',
  'stop',
  'clipPath',
  'marker',
  'pattern',
  'mask',
  'use',
  'symbol',
])

// Attributes whose value is never read as CSS or a URL. Lower-cased.
const PLAIN_ATTRIBUTES = new Set(
  [
    'id',
    'class',
    'role',
    'xmlns',
    'xmlns:xlink',
    'xml:space',
    'viewBox',
    'preserveAspectRatio',
    'transform',
    'd',
    'points',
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
    'fx',
    'fy',
    'dx',
    'dy',
    'width',
    'height',
    'offset',
    'rotate',
    'textLength',
    'lengthAdjust',
    'startOffset',
    'pathLength',
    'gradientUnits',
    'gradientTransform',
    'spreadMethod',
    'patternUnits',
    'patternContentUnits',
    'patternTransform',
    'clipPathUnits',
    'maskUnits',
    'maskContentUnits',
    'markerWidth',
    'markerHeight',
    'markerUnits',
    'refX',
    'refY',
    'orient',
  ].map((a) => a.toLowerCase())
)

// Attributes read as CSS: presentation attributes, and `style`. Checked for
// anything that fetches (see UNSAFE_CSS).
const CSS_ATTRIBUTES = new Set([
  'style',
  'fill',
  'fill-opacity',
  'fill-rule',
  'stroke',
  'stroke-width',
  'stroke-dasharray',
  'stroke-dashoffset',
  'stroke-linecap',
  'stroke-linejoin',
  'stroke-miterlimit',
  'stroke-opacity',
  'opacity',
  'color',
  'cursor',
  'display',
  'visibility',
  'font-family',
  'font-size',
  'font-style',
  'font-weight',
  'font-variant',
  'text-anchor',
  'text-decoration',
  'dominant-baseline',
  'alignment-baseline',
  'baseline-shift',
  'letter-spacing',
  'word-spacing',
  'stop-color',
  'stop-opacity',
  'clip-path',
  'clip-rule',
  'mask',
  'marker-start',
  'marker-mid',
  'marker-end',
  'paint-order',
  'vector-effect',
  'shape-rendering',
  'text-rendering',
])

const LINK_ATTRIBUTES = new Set(['href', 'xlink:href'])

// A value that runs script or loads a document, once spaces and control
// characters are taken out (`java\tscript:` is still `javascript:`).
const SCRIPT_VALUE = /^(?:javascript:|vbscript:|data:text\/html)/
const IGNORED_CHARS = /[\s\u0000-\u001f\u007f-\u009f]/g

// CSS that fetches something: a `url(...)` pointing anywhere but this
// document (`url(#arrow)` is fine), `image()`, `image-set()` (and the
// `-webkit-` one), `cross-fade()`, `src()`, an old IE `expression(...)`, or a
// CSS escape that could spell any of them.
const UNSAFE_CSS =
  /url\((?![\s'"]*#)|(?:^|[^\w-])image\(|image-set\(|cross-fade\(|(?:^|[^\w-])src\(|expression\(|\\/i

// A path inside the app: one leading slash, not `//host` or `/\host`.
const APP_PATH = /^\/(?![/\\])/
const WEB_ADDRESS = /^https?:\/\//i
// Dropped by the URL parser wherever they appear, so `/\t/evil.example` is
// `//evil.example`.
const URL_IGNORED = /[\t\n\r]/g

/** Whether `raw` is a web address, a path in the app, or neither. */
function linkKind(raw: string): 'web' | 'app' | null {
  const href = raw.replace(URL_IGNORED, '').trim()
  if (WEB_ADDRESS.test(href)) return 'web'
  if (!APP_PATH.test(href)) return null
  try {
    return new URL(href, window.location.origin).origin === window.location.origin ? 'app' : null
  } catch {
    return null
  }
}

const POSITIONED = /(^|[;{\s])position\s*:/i

function keepAttribute(el: Element, name: string, value: string): boolean {
  const lower = name.toLowerCase()
  if (SCRIPT_VALUE.test(value.replace(IGNORED_CHARS, '').toLowerCase())) return false
  if (lower.startsWith('data-') || lower.startsWith('aria-')) return true
  if (PLAIN_ATTRIBUTES.has(lower)) return true
  if (CSS_ATTRIBUTES.has(lower)) {
    if (UNSAFE_CSS.test(value)) return false
    // A positioned element (the outer <svg> honours it) could be stretched over
    // the whole page.
    return !(lower === 'style' && POSITIONED.test(value))
  }
  if (LINK_ATTRIBUTES.has(lower)) {
    // Only `<a>` links out (see tidyLink); anything else may only point within
    // the drawing, as a `<use>` does.
    return el.localName === 'a' ? linkKind(value) !== null : value.trim().startsWith('#')
  }
  // `target` and `rel` are set by tidyLink.
  return el.localName === 'a' && (lower === 'target' || lower === 'rel')
}

/**
 * Give a link the same treatment as links in wiki text: a web address opens
 * in a new tab with no opener or referrer, an app path (`/campaigns/...`)
 * opens in place, and anything else stops being a link. The `<a>` itself
 * stays, as it carries the node's position.
 */
function tidyLink(a: Element) {
  const href = a.getAttribute('href') ?? a.getAttribute('xlink:href')
  if (href !== null && linkKind(href) === 'web') {
    a.setAttribute('target', '_blank')
    a.setAttribute('rel', 'noopener noreferrer')
  } else {
    a.removeAttribute('target')
    a.removeAttribute('rel')
  }
}

function tidyChildren(parent: Node) {
  for (const node of Array.from(parent.childNodes)) {
    if (node.nodeType === Node.TEXT_NODE) continue
    const el = node as Element
    if (
      node.nodeType !== Node.ELEMENT_NODE ||
      el.namespaceURI !== SVG_NS ||
      !ELEMENTS.has(el.localName)
    ) {
      node.remove()
      continue
    }
    for (const name of el.getAttributeNames()) {
      if (!keepAttribute(el, name, el.getAttribute(name) ?? '')) el.removeAttribute(name)
    }
    if (el.localName === 'a') tidyLink(el)
    tidyChildren(el)
  }
}

/**
 * Parse Mermaid's SVG and keep only the drawing: allow-listed SVG elements
 * and attributes, CSS that fetches nothing, and links tidied. Anything not
 * in the SVG namespace goes, with its contents - HTML, MathML, and whatever
 * a `<title>` would read as HTML. Returns the nodes to mount as they are.
 */
export function tidyDiagram(svg: string): DocumentFragment {
  const template = document.createElement('template')
  template.innerHTML = svg
  tidyChildren(template.content)
  return template.content
}
