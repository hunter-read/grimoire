/**
 * Lazy Mermaid loading for wiki diagrams.
 *
 * Mermaid is large, and most wiki pages have no diagram, so it is imported
 * dynamically rather than bundled - the same reason `three.ts` exists. Vite
 * splits the `import()` below into its own chunks, fetched the first time a
 * page with a ```mermaid fence scrolls a diagram into view, and cached by the
 * browser after that. The main bundle is unaffected.
 */

// Mermaid 13's `default` and `dark` are new indigo themes; `classic` and
// `classic-dark` are the look diagrams have always had here.
export type MermaidTheme = 'classic' | 'classic-dark'

/** The light/dark app colour mode, as Mermaid's theme name. */
export function mermaidTheme(colorMode: string | null): MermaidTheme {
  return colorMode === 'light' ? 'classic' : 'classic-dark'
}

// Mermaid 13 no longer sanitises its output (v12 ran DOMPurify), so
// `tidyDiagram` keeps what reaches the page to drawing. Elements that are never
// part of a diagram drawn with SVG-text labels, and that could run script, load
// a page or rewrite another element's attributes (`<set attributeName="href">`)
// go, with everything inside them. Compared lower-cased: the HTML parser keeps
// SVG's camelCase names.
const NOT_DRAWN = new Set([
  'script',
  'style',
  'foreignobject',
  'animate',
  'animatemotion',
  'animatetransform',
  'animatecolor',
  'set',
  'discard',
  'handler',
  'listener',
  'form',
  'input',
  'button',
  'select',
  'textarea',
  'img',
  'iframe',
  'frame',
  'frameset',
  'object',
  'embed',
  'applet',
  'audio',
  'video',
  'base',
  'link',
  'meta',
  'template',
])
const LINK_ATTRS = ['href', 'xlink:href']
// A value that runs script or loads a document, once spaces and control
// characters are taken out (`java\tscript:` is still `javascript:`).
const SCRIPT_VALUE = /^(?:javascript:|vbscript:|data:text\/html)/
const IGNORED_CHARS = /[\s\u0000-\u001f\u007f-\u009f]/g
// `url(...)` pointing anywhere but this document (`url(#arrow)` is fine), an
// old IE `expression(...)`, or a CSS escape that could spell either.
const UNSAFE_CSS = /url\((?![\s'"]*#)|expression\(|\\/i

// Config keys a diagram can't set for itself with a `%%{init}%%` directive or a
// `config:` frontmatter block. Mermaid's own list (which it always holds), then
// what keeps the styling as the app's. Mermaid 13 removed `htmlLabels` (labels
// are always SVG text) and `themeCSS` (no author stylesheet); they stay listed
// in case a plugin ever brings either back.
const LOCKED_KEYS = [
  'secure',
  'securityLevel',
  'startOnLoad',
  'maxTextSize',
  'suppressErrorRendering',
  'maxEdges',
  'htmlLabels',
  'themeCSS',
  'themeVariables',
  'fontFamily',
]

// A path inside the app: one leading slash, not `//host` or `/\host`.
const APP_PATH = /^\/(?![/\\])/
const WEB_ADDRESS = /^https?:\/\//i

/** Drop the attributes of `el` that could run script or fetch something. */
function tidyAttributes(el: Element) {
  const isLink = el.localName === 'a'
  for (const name of el.getAttributeNames()) {
    const lower = name.toLowerCase()
    const value = el.getAttribute(name) ?? ''
    const drop =
      lower.startsWith('on') ||
      lower === 'src' ||
      lower === 'data' ||
      SCRIPT_VALUE.test(value.replace(IGNORED_CHARS, '').toLowerCase()) ||
      UNSAFE_CSS.test(value) ||
      // Only `<a>` links out (see below); anything else may point within the
      // drawing, as a marker or `<use>` does.
      (!isLink && LINK_ATTRS.includes(lower) && !value.trim().startsWith('#'))
    if (drop) el.removeAttribute(name)
  }
}

/**
 * Make a rendered diagram safe to put on the page, and give its links the same
 * treatment as links in wiki text.
 *
 * Mermaid 13 no longer sanitises its output, so this is a plain allow/deny pass
 * over the parsed SVG: elements in `NOT_DRAWN` go, and so do event handlers,
 * `src`/`data`, script or HTML-document values, external `url(...)`s in any
 * attribute (the root's inline CSS variables stay), and `href`s other than an
 * `<a>`'s or an in-document `#fragment`.
 *
 * On `<a>`: a web address opens in a new tab with no opener or referrer, an app
 * path (`/campaigns/...`) opens in place, and anything else stops being a link.
 * Mermaid writes `click X href "..."` targets and links in labels as SVG `<a>`.
 * The `<a>` itself stays, as it carries the node's position.
 */
export function tidyDiagram(svg: string): string {
  const template = document.createElement('template')
  template.innerHTML = svg
  const root = template.content
  root.querySelectorAll('*').forEach((el) => {
    if (NOT_DRAWN.has(el.localName.toLowerCase())) el.remove()
    else tidyAttributes(el)
  })
  root.querySelectorAll('a').forEach((a) => {
    a.removeAttribute('target')
    a.removeAttribute('rel')
    for (const name of LINK_ATTRS) {
      const href = a.getAttribute(name)?.trim()
      if (href !== undefined && !WEB_ADDRESS.test(href) && !APP_PATH.test(href)) {
        a.removeAttribute(name)
      }
    }
    const href = (a.getAttribute('href') ?? a.getAttribute('xlink:href') ?? '').trim()
    if (WEB_ADDRESS.test(href)) {
      a.setAttribute('target', '_blank')
      a.setAttribute('rel', 'noopener noreferrer')
    }
  })
  return template.innerHTML
}

/**
 * Render a diagram to an SVG string.
 *
 * `securityLevel: 'strict'` is Mermaid's default, set explicitly so it can't
 * drift: links are limited to http, https, mailto and relative addresses, and
 * `click` callbacks are ignored. Wiki text is user-authored and shown to other
 * campaign members, so never loosen it. Mermaid 13 draws every label as SVG
 * text: markdown strings, `<br>` and simple formatting tags (`<b>`, `<i>`, ...)
 * work, other tags show as written, and so does `<img>` while `imageLabels`
 * stays off (it would fetch any address a diagram names).
 * `tidyDiagram` then sees to the links.
 *
 * Rendering doesn't touch the DOM: a bad diagram rejects with Mermaid's error
 * and leaves nothing behind. The SVG carries its styling as attributes and an
 * inline `style` of CSS variables, with no `<style>` element.
 */
export async function renderMermaid(id: string, source: string, theme: MermaidTheme) {
  const { default: mermaid } = await import('mermaid')
  // Global, but every diagram on a page shares the one app theme.
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: 'strict',
    imageLabels: false,
    secure: LOCKED_KEYS,
    theme,
  })
  const { svg } = await mermaid.render(id, source)
  return tidyDiagram(svg)
}
