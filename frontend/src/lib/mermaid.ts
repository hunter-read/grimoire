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

// Never part of a diagram Mermaid draws with labels as SVG text; a label that
// brings one in loses it. Mermaid 13 draws none of them, so this only matters
// if that changes.
const NOT_DRAWN = 'foreignObject, form, input, button, select, textarea, iframe, object, embed'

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

/**
 * Give the links in a rendered diagram the same treatment as links in wiki
 * text: a web address opens in a new tab with no opener or referrer, an app
 * path (`/campaigns/...`) opens in place, and anything else stops being a link.
 * Mermaid writes `click X href "..."` targets and sequence-diagram actor links
 * as SVG `<a xlink:href>`. The `<a>` itself stays, as it carries the node's
 * position.
 */
export function tidyDiagram(svg: string): string {
  const template = document.createElement('template')
  template.innerHTML = svg
  const root = template.content
  root.querySelectorAll(NOT_DRAWN).forEach((el) => el.remove())
  root.querySelectorAll('a').forEach((a) => {
    const href = (a.getAttribute('href') ?? a.getAttribute('xlink:href') ?? '').trim()
    a.removeAttribute('target')
    a.removeAttribute('rel')
    if (WEB_ADDRESS.test(href)) {
      a.setAttribute('target', '_blank')
      a.setAttribute('rel', 'noopener noreferrer')
    } else if (!APP_PATH.test(href)) {
      a.removeAttribute('href')
      a.removeAttribute('xlink:href')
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
