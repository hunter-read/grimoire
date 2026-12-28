import type { TocNode } from './TocEntry'

// Letters and digits only: the page may show a mark or a space that the
// contents left out.
const key = (text: string | null) => (text ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')

/**
 * The heading on the drawn page that a contents entry stands for: the one at its
 * position if the text agrees, else the first with the same text.
 */
export default function findHeading(page: HTMLElement, node: TocNode): HTMLElement | undefined {
  const headings = [...page.querySelectorAll<HTMLElement>('h1, h2, h3, h4, h5, h6')].filter((h) =>
    h.textContent?.trim()
  )
  const wanted = key(node.title)
  const same = (h: HTMLElement | undefined) => !!h && key(h.textContent) === wanted
  const placed = headings[node.position ?? -1]
  return same(placed) ? placed : headings.find(same)
}
