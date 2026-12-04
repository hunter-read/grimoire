import { useState, useLayoutEffect, type RefObject } from 'react'

// Space left below the element so it stops short of the window edge instead of
// running flush against it (matches the surrounding views' 24px padding).
const BOTTOM_GAP = 24

/**
 * Where the element's scroll area ends on screen, and how far it is scrolled.
 *
 * The app scrolls inside `<main>`, which pads its bottom by whatever is fixed
 * over it (the audio player, the mobile nav bar). Measuring to the window edge
 * instead put the editor's Save button underneath the player (#1046).
 */
function scrollArea(el: HTMLElement): { bottom: number; scrolled: number } {
  let scrolled = 0
  for (let node = el.parentElement; node; node = node.parentElement) {
    scrolled += node.scrollTop
    if (node.tagName === 'MAIN') {
      const padding = parseFloat(getComputedStyle(node).paddingBottom) || 0
      return { bottom: node.getBoundingClientRect().bottom - padding, scrolled }
    }
  }
  return { bottom: window.innerHeight, scrolled }
}

/**
 * Height that makes `ref`'s element reach the bottom of the viewport.
 *
 * The wiki editor is mounted at different depths (the full-page notes view, the
 * campaign detail tab) and its distance from the top changes as headers show
 * and hide, so the offset is measured from the live element rather than
 * hardcoded per host. Returns `null` until measured, and whenever the available
 * space is below `min` — callers then fall back to natural content height, so a
 * short window scrolls the page normally instead of squashing the editor.
 *
 * `ready` guards the first measurement: a caller that renders a placeholder
 * (spinner, empty state) before the real element exists passes `false` until
 * the ref is populated, so the measurement isn't taken — and missed — while the
 * ref is still empty.
 */
export interface FillViewportOptions {
  min?: number
  enabled?: boolean
  ready?: boolean
}

export default function useFillViewport(
  ref: RefObject<HTMLElement | null>,
  { min = 320, enabled = true, ready = true }: FillViewportOptions = {}
): number | null {
  const [height, setHeight] = useState<number | null>(null)

  useLayoutEffect(() => {
    if (!enabled || !ready) {
      setHeight(null)
      return
    }
    const measure = () => {
      const el = ref.current
      if (!el) return
      // Measure against the element's own top edge. Reading it while a height is
      // already applied is safe: the top doesn't depend on our own height, since
      // the element is laid out top-down from content above it.
      // Taken as if nothing were scrolled, or a reflow while the user is further
      // down the page would count the part scrolled past as room to grow into.
      const { bottom, scrolled } = scrollArea(el)
      const top = el.getBoundingClientRect().top + scrolled
      const avail = bottom - top - BOTTOM_GAP
      const next = avail >= min ? avail : null
      // Keep the identical value so an observer firing on our own resize (we
      // observe the element we size) can't loop or land a stray re-render on
      // top of the editor's caret bookkeeping.
      setHeight((prev) => (prev === next ? prev : next))
    }
    measure()
    window.addEventListener('resize', measure)
    // Content above the editor (a wrapping toolbar, a header that hides on
    // mobile) can reflow without a resize event, which moves our top edge.
    // Only the document is observed, never the element we size — watching our
    // own target would feed each height we set straight back in as a resize.
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null
    ro?.observe(document.documentElement)
    // Its padding, and so its content box, changes as the audio player opens.
    const main = ref.current?.closest('main')
    if (main) ro?.observe(main)
    return () => {
      window.removeEventListener('resize', measure)
      ro?.disconnect()
    }
  }, [ref, min, enabled, ready])

  return height
}
