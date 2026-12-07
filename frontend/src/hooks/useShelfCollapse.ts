import { useMemo } from 'react'
import useSessionState from './useSessionState'
import useCollapsedSet from './useCollapsedSet'
import { defaultCollapsedFromCounts } from '../utils/autoCollapse'
import type { ShelfNode } from '../components/system/shelfTree'
import type { SetState } from '../components/system/systemDetailHelpers'

export interface ShelfCollapse {
  collapsedCats: Set<string>
  collapsedSubfolders: Set<string>
  /** Nothing left to collapse: every category and every subfolder is down. */
  allCollapsed: boolean
  collapseAll: () => void
  expandAll: () => void
  toggleCat: (cat: string) => void
  toggleSubfolder: (key: string) => void
}

/**
 * Which of a system shelf's categories and subfolders are collapsed, for
 * SystemDetailView: each persisted per system for the session, with collapse /
 * expand all over both.
 */
export default function useShelfCollapse(
  systemId: string | undefined,
  shelf: Record<string, ShelfNode>
): ShelfCollapse {
  const [collapsedSubfolders, setCollapsedSubfolders] = useSessionState(
    `grimoire:system:${systemId}:subfolders`,
    new Set()
  ) as [Set<string>, SetState<Set<string>>]

  // A long system starts with its categories collapsed (a small core stays
  // open) until the user opens or closes one; see autoCollapse.ts. Counted on
  // the matching books, so narrowing the list opens the categories it leaves.
  const categoryCounts = useMemo(
    () => Object.fromEntries(Object.entries(shelf).map(([cat, node]) => [cat, node.count])),
    [shelf]
  )
  const [collapsedCats, setCollapsedCats] = useCollapsedSet(
    `grimoire:system:${systemId}:collapsed`,
    defaultCollapsedFromCounts(categoryCounts)
  ) as [Set<string>, SetState<Set<string>>]
  // Every subfolder below every category, keyed as BookFolderGroup keys them.
  // Collapse/expand all used to set the category state alone, leaving the
  // subfolders however the user last left them; the media galleries' allKeys
  // (useMediaGallery.ts) has always covered both. buildShelf builds the whole
  // folder tree up front — only the books under a node load lazily — so this
  // is complete without asking the server for anything.
  const allFolderKeys = useMemo(() => {
    const keys = new Set<string>()
    const walk = (node: ShelfNode) => {
      for (const child of Object.values(node.folders)) {
        keys.add(`${child.category}::${child.path}`)
        walk(child)
      }
    }
    Object.values(shelf).forEach(walk)
    return keys
  }, [shelf])

  const allCatKeys = Object.keys(shelf)
  // Nothing left to collapse only when the subfolders are down too.
  const allCollapsed =
    collapsedCats.size === allCatKeys.length &&
    [...allFolderKeys].every((k) => collapsedSubfolders.has(k))
  const collapseAll = () => {
    setCollapsedCats(new Set(allCatKeys))
    setCollapsedSubfolders(new Set(allFolderKeys))
  }
  const expandAll = () => {
    setCollapsedCats(new Set())
    setCollapsedSubfolders(new Set())
  }

  const toggleCat = (cat: string) =>
    setCollapsedCats((prev) => {
      const next = new Set(prev)
      if (next.has(cat)) next.delete(cat)
      else next.add(cat)
      return next
    })

  const toggleSubfolder = (key: string) =>
    setCollapsedSubfolders((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })

  return {
    collapsedCats,
    collapsedSubfolders,
    allCollapsed,
    collapseAll,
    expandAll,
    toggleCat,
    toggleSubfolder,
  }
}
