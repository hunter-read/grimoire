import { useEffect, useRef, type RefObject } from 'react'

/** Asks whether the open edit may be left; false to stay. */
export type LeaveGuard = () => boolean

interface Options {
  /** There is something unsaved, so closing the tab asks first. */
  dirty: boolean
  /** Leaving within the app would not save it either, so that asks too. */
  ask: boolean
  message: string
  /** Filled in for the parent, whose own buttons can close the editor. */
  guardRef?: RefObject<LeaveGuard | null>
}

/**
 * Warn before leaving with unsaved changes.
 *
 * The app's router can't block a navigation, so links are caught on their way
 * to it. The Back button isn't: there the browser's draft is what's left.
 */
export default function useLeaveGuard({ dirty, ask, message, guardRef }: Options) {
  useEffect(() => {
    if (!dirty) return undefined
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', onUnload)
    return () => window.removeEventListener('beforeunload', onUnload)
  }, [dirty])

  const guard = useRef<LeaveGuard>(() => true)
  guard.current = () => !ask || confirm(message)

  useEffect(() => {
    if (guardRef) guardRef.current = () => guard.current()
    const onClick = (e: MouseEvent) => {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
      const link = (e.target as Element | null)?.closest?.<HTMLAnchorElement>('a[href]')
      if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self')) return
      const to = new URL(link.href, location.href)
      // Another site unloads the page, which asks by itself; the same page
      // (a heading, the note already open) doesn't close anything.
      if (to.origin !== location.origin) return
      if (to.pathname === location.pathname && to.search === location.search) return
      if (guard.current()) return
      e.preventDefault()
      e.stopPropagation()
    }
    document.addEventListener('click', onClick, true)
    return () => {
      document.removeEventListener('click', onClick, true)
      if (guardRef) guardRef.current = null
    }
  }, [guardRef])
}
