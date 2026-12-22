import { useLayoutEffect } from 'react'
import type { RefObject } from 'react'

const HEIGHT = '--folder-height'

/** How tall a closed folder is, for one that is not drawn in full. */
export const FOLDER_HEIGHT = `var(${HEIGHT}, 78px)`

/** One list's observer, shared by its rows. */
interface Sizes {
  observer: ResizeObserver
  /** Each measured row: the mode it is drawn in, and its height once known. */
  rows: Map<Element, { mode: string; height?: number }>
  width?: number
  mode?: string
}

const lists = new WeakMap<HTMLElement, Sizes>()

function sizesOf(list: HTMLElement): Sizes {
  const known = lists.get(list)
  if (known) return known
  const sizes: Sizes = {
    rows: new Map(),
    observer: new ResizeObserver((entries) => {
      const seen = entries.flatMap(({ target, borderBoxSize: [box] }) => {
        const known = sizes.rows.get(target)
        return known ? [{ row: target as HTMLElement, known, box }] : []
      })
      if (!seen.length) return
      const [{ known, box }] = seen
      const width = box.inlineSize
      if (width !== sizes.width) {
        // Buttons and tags wrap differently now, so no earlier height holds.
        for (const row of list.children) (row as HTMLElement).style.removeProperty(HEIGHT)
      }
      // The usual height is set once for a width and mode, and again only when
      // most rows change together (tags or a font arriving): one that followed
      // each row scrolled to would move the whole list every time.
      const changed = seen.filter((s) => s.known.height !== undefined).length
      if (width !== sizes.width || known.mode !== sizes.mode || changed * 2 > sizes.rows.size) {
        const heights = seen.map((s) => s.box.blockSize).sort((a, b) => a - b)
        list.style.setProperty(HEIGHT, `${heights[heights.length >> 1]}px`)
        sizes.width = width
        sizes.mode = known.mode
      }
      seen.forEach((s) => {
        s.known.height = s.box.blockSize
        s.row.style.setProperty(HEIGHT, `${s.box.blockSize}px`)
      })
    }),
  }
  lists.set(list, sizes)
  return sizes
}

/**
 * Measure the closed folders of a long list that are drawn in full, so the ones
 * that are not (see MediaFolderRow) take up the same room: a folder drawn
 * before keeps the height it had, and the rest take the usual one.
 *
 * The heights are handed down as a CSS variable (`FOLDER_HEIGHT`), on the row
 * and on the list, so a new one redraws no folder. `mode` names whatever else
 * changes how a folder is laid out: a new one drops the heights known so far.
 */
export default function useFolderHeight(
  ref: RefObject<HTMLElement | null>,
  measure: boolean,
  mode: string
) {
  useLayoutEffect(() => {
    ref.current?.style.removeProperty(HEIGHT)
  }, [ref, mode])

  useLayoutEffect(() => {
    const row = ref.current
    const list = row?.parentElement
    if (!measure || !row || !list || typeof ResizeObserver === 'undefined') return undefined
    const sizes = sizesOf(list)
    sizes.rows.set(row, { mode })
    sizes.observer.observe(row)
    return () => {
      sizes.rows.delete(row)
      sizes.observer.unobserve(row)
    }
  }, [ref, measure, mode])
}
