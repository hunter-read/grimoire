/**
 * Lazy Mermaid loading for wiki diagrams.
 *
 * Mermaid is large, and most wiki pages have no diagram, so it is imported
 * dynamically rather than bundled - the same reason `three.ts` exists. Vite
 * splits the `import()` below into its own chunks, fetched the first time a
 * page with a ```mermaid fence scrolls a diagram into view, and cached by the
 * browser after that. The main bundle is unaffected.
 */

import { tidyDiagram } from './tidyDiagram'

// Mermaid 13's `default` and `dark` are new indigo themes; `classic` and
// `classic-dark` are the look diagrams have always had here.
export type MermaidTheme = 'classic' | 'classic-dark'

/** The light/dark app colour mode, as Mermaid's theme name. */
export function mermaidTheme(colorMode: string | null): MermaidTheme {
  return colorMode === 'light' ? 'classic' : 'classic-dark'
}

// Config keys a diagram can't set for itself with a `%%{init}%%` directive or a
// `config:` frontmatter block. Mermaid's own list (which it always holds), then
// what keeps the theme, colours and font as the app's. Mermaid 13 removed `htmlLabels` (labels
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
  'theme',
  'themeVariables',
  'fontFamily',
]

/**
 * Render a diagram to SVG nodes, ready to mount.
 *
 * `securityLevel: 'strict'` is Mermaid's default, set explicitly so it can't
 * drift: links are limited to http, https, mailto and relative addresses, and
 * `click` callbacks are ignored. Wiki text is user-authored and shown to other
 * campaign members, so never loosen it. Mermaid 13 draws every label as SVG
 * text: markdown strings, `<br>` and simple formatting tags (`<b>`, `<i>`, ...)
 * work, other tags show as written, and so does `<img>` while `imageLabels`
 * stays off (it would fetch any address a diagram names).
 * `tidyDiagram` then keeps the output to drawing and sees to the links.
 *
 * Rendering doesn't touch the DOM: a bad diagram rejects with Mermaid's error
 * and leaves nothing behind. The SVG carries its styling as attributes and an
 * inline `style` of CSS variables, with no `<style>` element.
 */
export async function renderMermaid(
  id: string,
  source: string,
  theme: MermaidTheme
): Promise<DocumentFragment> {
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
