import { useState, type Dispatch, type SetStateAction } from 'react'
import { campaigns, type ApiError, type Schema } from '../../../api'
import type { Translate } from '../../../i18n'
import { descendantIds } from '../wikiShared'
import type { SetSelectedId } from './useWikiNoteParam'
import type { LoadList } from './useWikiPageList'

type WikiPage = Schema<'WikiPageListItem'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>

interface Options {
  campaignId: string
  pages: WikiPage[] | null
  selectedId: string | null
  setSelectedId: SetSelectedId
  setPage: Dispatch<SetStateAction<WikiPageDetail | null>>
  loadList: LoadList
  t: Translate
}

/**
 * Ctrl/Cmd-click multiselect over the tree, for exporting or clearing a subset
 * of notes, and the bulk delete-or-hide the confirm dialog runs on it.
 */
export default function useWikiBulkSelection({
  campaignId,
  pages,
  selectedId,
  setSelectedId,
  setPage,
  loadList,
  t,
}: Options) {
  // Empty set = not in multiselect mode.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())
  const [bulkOpen, setBulkOpen] = useState(false)

  // --- Multiselect (Ctrl/Cmd-click) ---
  // Ctrl/Cmd-click *adds to* what is already selected, and what is already
  // selected includes the note you are reading. So the first such click on a
  // fresh selection seeds it with the open note before toggling the clicked one
  // — matching every file manager and list UI, where the highlighted row is part
  // of the selection rather than something the modifier silently discards.
  //
  // Seeding happens before the toggle, so ctrl-clicking the open note itself
  // deselects it (as it would anywhere else) rather than being a special case.
  // Doing it in that order also keeps the result independent of whether the
  // `?note=` URL update has committed yet, which a "cancel out" scheme would
  // silently depend on.
  const toggleSelected = (id: string) =>
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.size === 0 && selectedId) next.add(selectedId)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const clearSelection = () => setSelectedIds(new Set())
  const multiSelecting = selectedIds.size > 0

  // Split the selection the way the confirm dialog reports it: notes the user
  // authored are deleted, the rest can only be hidden. A note the GM may delete
  // without having written it is hidden here too - the dialog promises to
  // delete only the user's own - and deleted from its own page instead. Hiding
  // a parent takes its children with it, so those are counted for the warning.
  const selectedPages = pages ? pages.filter((p) => selectedIds.has(p.id)) : []
  const deletable = (p: (typeof selectedPages)[number]) => p.can_delete && p.is_mine
  const toDelete = selectedPages.filter(deletable)
  const toHide = selectedPages.filter((p) => !deletable(p) && !p.is_hidden)
  // Children swept along by hiding a parent, excluding any already selected in
  // their own right so they aren't counted twice.
  const hiddenChildCount = pages
    ? [...new Set(toHide.flatMap((p) => [...descendantIds(p.id, pages)]))].filter(
        (id) => !selectedIds.has(id)
      ).length
    : 0

  // One request per note, so a failure can land partway through. The notes
  // already handled are gone from the list by then; the dialog stays open on the
  // rest with the error, and confirming again picks up where it stopped.
  const [bulkBusy, setBulkBusy] = useState(false)
  const [bulkError, setBulkError] = useState('')
  const runBulkAction = async () => {
    if (bulkBusy) return
    setBulkBusy(true)
    setBulkError('')
    const done = new Set<string>()
    let failure: unknown = null
    try {
      for (const p of toDelete) {
        await campaigns.deleteWikiPage(campaignId, p.id)
        done.add(p.id)
      }
      for (const p of toHide) {
        await campaigns.hideWikiPage(campaignId, p.id)
        done.add(p.id)
      }
    } catch (e) {
      failure = e
    }
    setBulkBusy(false)
    // The open note may have just been deleted or hidden out of the list.
    if (selectedId && done.has(selectedId)) {
      setSelectedId(null)
      setPage(null)
    }
    loadList()
    if (failure) {
      setSelectedIds((prev) => new Set([...prev].filter((id) => !done.has(id))))
      setBulkError((failure as ApiError | null)?.message || t('common.error'))
      return
    }
    setBulkOpen(false)
    clearSelection()
  }
  const closeBulk = () => {
    setBulkOpen(false)
    setBulkError('')
  }

  return {
    selectedIds,
    toggleSelected,
    clearSelection,
    multiSelecting,
    bulkOpen,
    setBulkOpen,
    toDelete,
    toHide,
    hiddenChildCount,
    bulkBusy,
    bulkError,
    runBulkAction,
    closeBulk,
  }
}
