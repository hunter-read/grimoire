import { useLayoutEffect, useState } from 'react'
import type { RefObject } from 'react'
import scrollParent from '../utils/scrollParent'

// How far beyond the scroller's edges still counts as near. The same distance
// LoadMoreSentinel looks ahead, so a folder is drawn in time to load.
const MARGIN = 800

/** One list's observer, shared by its rows. */
interface Watch {
  root: HTMLElement | null
  observer: IntersectionObserver
  rows: Map<Element, (near: boolean) => void>
}

const watches = new Map<Element, Watch>()

function watch(list: Element): Watch {
  const known = watches.get(list)
  if (known) return known
  const root = scrollParent(list)
  const rows: Watch['rows'] = new Map()
  const observer = new IntersectionObserver(
    (entries) => entries.forEach((e) => rows.get(e.target)?.(e.isIntersecting)),
    { root, rootMargin: `${MARGIN}px 0px` }
  )
  const made = { root, observer, rows }
  watches.set(list, made)
  return made
}

/**
 * Whether a row of a long list is in view or close to it, so a row far from
 * the reader can draw less of itself.
 *
 * The rows of one list (siblings) share an observer. Where a row starts is read
 * before the first paint, so the rows a page opens on are drawn in full from
 * the start. After a jump the observer reports a frame or two later.
 * A row holding the keyboard focus stays near, however far it is scrolled:
 * taking the focused control away would drop the reader back at the page's top.
 */
export default function useNearViewport(ref: RefObject<HTMLElement | null>): boolean {
  const [near, setNear] = useState(false)

  useLayoutEffect(() => {
    const el = ref.current
    const list = el?.parentElement
    if (!el || !list || typeof IntersectionObserver === 'undefined') {
      setNear(true)
      return undefined
    }
    const { root, observer, rows } = watch(list)
    const view = root?.getBoundingClientRect() ?? { top: 0, bottom: window.innerHeight }
    const box = el.getBoundingClientRect()
    setNear(box.bottom >= view.top - MARGIN && box.top <= view.bottom + MARGIN)
    rows.set(el, (next) => setNear(next || el.contains(document.activeElement)))
    observer.observe(el)
    return () => {
      rows.delete(el)
      observer.unobserve(el)
      if (rows.size) return
      observer.disconnect()
      watches.delete(list)
    }
  }, [ref])

  return near
}
