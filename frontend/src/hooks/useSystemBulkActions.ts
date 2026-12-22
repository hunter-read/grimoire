import { useState } from 'react'
import { bulk as bulkApi, type Schema } from '../api'
import useBulkSelection, { type BulkSelection } from './useBulkSelection'
import useBulkMerge from './useBulkMerge'
import type { Shelf } from './useShelf'
import { movesBook, type SetState } from '../components/system/systemDetailHelpers'

type Book = Schema<'BookOut'>

export interface SystemBulkActions {
  bulk: BulkSelection<string>
  bulkMode: boolean
  selectedBookIds: Set<string>
  totalSelected: number
  bulkApplying: boolean
  showAddToCampaign: boolean
  setShowAddToCampaign: SetState<boolean>
  showBulkEdit: boolean
  setShowBulkEdit: SetState<boolean>
  merge: ReturnType<typeof useBulkMerge>
  selectedBookObjects: () => Book[]
  applyBulkTags: (newTags: string[]) => Promise<void>
  applyBookEdits: (edited: Record<string, Partial<Book>>) => void
}

/**
 * Whether an edit changes a book's tags: it carries tags that differ, in any
 * order, from the book as the shelf has it - or the shelf does not have the
 * book loaded, and so cannot tell.
 */
function changesTags(before: Book | undefined, patch: Partial<Book>): boolean {
  if (!('tags' in patch)) return false
  if (!before) return true
  const key = (tags: readonly string[] | null | undefined) =>
    [...(tags || [])]
      .map((t) => t.toLowerCase())
      .sort()
      .join('\u0000')
  return key(before.tags) !== key(patch.tags)
}

/**
 * The system shelf's book multiselect for SystemDetailView: the selection, its
 * bulk tag / edit / add-to-campaign / merge actions, and applying book edits
 * back onto the shelf.
 */
export default function useSystemBulkActions({
  loadedBooks,
  updateBooks,
  reload,
  refreshFacets,
}: Pick<Shelf, 'loadedBooks' | 'updateBooks' | 'reload' | 'refreshFacets'>): SystemBulkActions {
  // Bulk multiselect (books only)
  const bulk = useBulkSelection()
  const { bulkMode, selectedIds: selectedBookIds, count: totalSelected } = bulk
  const [bulkApplying, setBulkApplying] = useState(false)
  const [showAddToCampaign, setShowAddToCampaign] = useState(false)
  const [showBulkEdit, setShowBulkEdit] = useState(false)

  // Merge (issue #589). A merge can fold a book into one in another category,
  // so the shelf is reloaded rather than patched.
  const merge = useBulkMerge(
    [...selectedBookIds].map((id) => ({ type: 'book', id: id as string })),
    () => {
      bulk.clear()
      reload()
    }
  )

  const selectedBookObjects = () => loadedBooks.filter((b) => selectedBookIds.has(b.id))

  // One request for the whole selection: the old per-book PATCH fan-out raced on
  // tag creation server-side and returned intermittent 500s (issue #270).
  const applyBulkTags = async (newTags: string[]) => {
    if (!newTags.length || totalSelected === 0 || bulkApplying) return
    setBulkApplying(true)
    try {
      const ids = [...selectedBookIds]
      if (!ids.length) return
      const { tags } = await bulkApi.addTags('book', ids, newTags)
      updateBooks((b) => (tags?.[b.id] ? { ...b, tags: tags[b.id] } : b))
      // A tag new to the shelf belongs in its filter menu.
      refreshFacets()
      // Selection is deliberately kept so tags can be applied one at a time to
      // the same batch (issue #256).
    } finally {
      setBulkApplying(false)
    }
  }

  const applyBookEdits = (edited: Record<string, Partial<Book>>) => {
    const byId = new Map(loadedBooks.map((b) => [b.id, b]))
    const moved = loadedBooks.some((b) => edited[b.id] && movesBook(b, edited[b.id]))
    if (moved) reload()
    else {
      updateBooks((b) => (edited[b.id] ? { ...b, ...edited[b.id] } : b))
      // A reload fetches the facets with everything else; a patch does not, so
      // a changed tag would be missing from the filter menu, or spelt as before.
      // The single editor sends the whole book, tags and all, so only tags that
      // differ from the shelf's copy count as a change.
      if (Object.entries(edited).some(([id, patch]) => changesTags(byId.get(id), patch)))
        refreshFacets()
    }
  }

  return {
    bulk,
    bulkMode,
    selectedBookIds,
    totalSelected,
    bulkApplying,
    showAddToCampaign,
    setShowAddToCampaign,
    showBulkEdit,
    setShowBulkEdit,
    merge,
    selectedBookObjects,
    applyBulkTags,
    applyBookEdits,
  }
}
