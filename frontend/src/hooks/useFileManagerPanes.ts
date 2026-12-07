import { useCallback, useRef, useState } from 'react'
import useLibraryPane from './useLibraryPane'
import type { PaneHandle, Side, SplitEdge } from '../components/files/fileManagerShared'

/**
 * The file manager's two panes and the split between them.
 *
 * Owns both panes' browse state, which edge (if any) the second pane is pinned
 * to, and which pane last opened a dialog so closing it can hand the keys back.
 */
export function useFileManagerPanes() {
  // Both panes start at the library root. Anchoring the first pane on `books`
  // hid the other collections behind a "go up" the user had no reason to guess
  // was there — maps, tokens and audio are managed here too.
  const primary = useLibraryPane('')
  const secondary = useLibraryPane('')
  // The two panes' imperative handles, and which of them last opened a dialog.
  // Every modal here is opened from a pane — by a key or by its context menu —
  // and closing one must hand the keys back to *that* pane rather than to
  // whichever happens to be first (issue #460).
  const paneRefs = useRef<Partial<Record<Side, PaneHandle | null>>>({})
  const focusSide = useRef<Side>('primary')
  const paneFor = useCallback(
    (side: Side) => (side === 'secondary' ? secondary : primary),
    [primary, secondary]
  )

  /**
   * Return the keys to the pane that opened the dialog.
   *
   * Deferred a frame: a modal closes by unmounting, and focusing while it is
   * still on screen loses the race with the browser moving focus to <body> as
   * the focused element inside it goes away.
   */
  const refocusPane = useCallback(() => {
    const side = focusSide.current
    requestAnimationFrame(() => paneRefs.current[side]?.focus())
  }, [])
  // null when only one pane is open; otherwise the edge the second pane is
  // pinned to ('right' | 'left' | 'top' | 'bottom').
  const [split, setSplit] = useState<SplitEdge | null>(null)

  // Refresh whatever is open. A move changes the source *and* the destination,
  // and with one pane both ends are frequently in the same tree.
  const refreshAll = useCallback(() => {
    primary.refresh()
    if (split) secondary.refresh()
  }, [primary, secondary, split])

  /** Open the second pane at `edge`, anchored on `folderPath`. */
  const pinTo = useCallback(
    (folderPath: string, edge: SplitEdge) => {
      secondary.navigate(folderPath)
      setSplit(edge)
    },
    [secondary]
  )

  /** Close one of the two panes, keeping the other.
   *
   * Closing the *primary* can't just drop it — the secondary is the pane the
   * user wants to keep, so its folder is adopted by the primary and the
   * secondary is the one that goes away. Either × therefore leaves a single
   * tree showing the folder the user kept.
   */
  const closePane = useCallback(
    (which: Side) => {
      if (which === 'primary') {
        primary.navigate(secondary.path)
      }
      setSplit(null)
      secondary.clearSelection()
    },
    [primary, secondary]
  )

  return {
    primary,
    secondary,
    paneRefs,
    focusSide,
    paneFor,
    refocusPane,
    split,
    refreshAll,
    pinTo,
    closePane,
  }
}

export default useFileManagerPanes
