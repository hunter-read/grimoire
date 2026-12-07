import { useState, useRef, type Dispatch, type RefObject, type SetStateAction } from 'react'
import { campaigns, type Schema } from '../../../api'
import type { LeaveGuard } from '../useLeaveGuard'
import type { StoredPage } from '../usePageSaver'
import { reportError } from './wikiViewHelpers'
import type { SetSelectedId } from './useWikiNoteParam'
import type { LoadList } from './useWikiPageList'

type WikiPage = Schema<'WikiPageListItem'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>

interface Options {
  campaignId: string
  setPage: Dispatch<SetStateAction<WikiPageDetail | null>>
  setEditing: Dispatch<SetStateAction<boolean>>
  setSelectedId: SetSelectedId
  setPages: Dispatch<SetStateAction<WikiPage[] | null>>
  filtersRef: RefObject<{ mine: boolean; includeHidden: boolean }>
  loadList: LoadList
}

/**
 * The page editor's open/close lifecycle: starting a new page (blank, under a
 * parent, a map page, or from a template), what happens once it is saved, and
 * the leave guard that asks before closing it with unsaved changes.
 */
export default function useWikiEditor({
  campaignId,
  setPage,
  setEditing,
  setSelectedId,
  setPages,
  filtersRef,
  loadList,
}: Options) {
  const [creating, setCreating] = useState(false)
  const [createParentId, setCreateParentId] = useState('')
  // "map" when New map page started the editor (issue #578).
  const [createPageType, setCreatePageType] = useState('note')
  // Content for a page started from a template: an unsaved draft PageEditor
  // opens with. Null for an ordinary blank New Page.
  const [draft, setDraft] = useState<Partial<WikiPageDetail> | null>(null)
  // Bumped every time a draft is applied. PageEditor seeds its fields from
  // `page` in useState initialisers, so swapping the prop on an editor that is
  // already open would leave the old (usually empty) body on screen — the
  // editor has to remount. Keyed on a counter rather than the draft itself
  // because a draft has no id, and picking the same template twice must still
  // reset the box.
  const [draftToken, setDraftToken] = useState(0)
  const [browsingTemplates, setBrowsingTemplates] = useState(false)

  const handleSaved = (saved: { id: string }) => {
    setCreating(false)
    setDraft(null)
    setEditing(false)
    loadList(saved.id)
    setSelectedId(saved.id)
    campaigns.getWikiPage(campaignId, saved.id).then(setPage).catch(reportError)
  }

  // Saved with the editor still open on it (or just closed by moving on): show
  // it in the tree and behind the editor without disturbing what is being typed.
  const handleStored = ({ id, changes, created, open }: StoredPage) => {
    setPage((p) => (p?.id === id ? { ...p, ...changes } : p))
    if (created && open) setSelectedId(id)
    if (!created && Object.keys(changes).every((k) => k === 'body' || k === 'updated_at')) return
    // Not loadList, which also navigates to the note that was open when it was
    // called. By the time this answers the user may be on another one, or have
    // left the notes altogether - that is when a closing editor saves.
    campaigns
      .listWikiPages(campaignId, filtersRef.current)
      .then(setPages)
      .catch(() => {})
  }

  // Asks before the buttons here close an editor with unsaved changes.
  const leaveGuard = useRef<LeaveGuard | null>(null)
  const mayLeave = () => leaveGuard.current?.() ?? true

  const startCreate = (parentId = '', pageType = 'note') => {
    if (!mayLeave()) return
    setDraft(null)
    // Same remount, the other way round: New Page while a template-filled
    // editor is open must come up blank rather than keeping that body.
    setDraftToken((n) => n + 1)
    setCreateParentId(parentId)
    setCreatePageType(pageType)
    setCreating(true)
    setEditing(false)
    setPage(null)
    setSelectedId(null)
  }

  // The new-page editor closed; `deletedId` is the page it had already saved
  // and then threw away, if any.
  const cancelCreate = (deletedId?: string | null) => {
    setCreating(false)
    setDraft(null)
    if (!deletedId) return
    setSelectedId(null)
    setPage(null)
    loadList()
  }

  // Open the template's content as an *unsaved* page. Nothing is written until
  // the GM hits save, so picking the wrong template costs a cancel rather than
  // a delete.
  const applyTemplate = (template: Partial<WikiPageDetail>) => {
    if (!mayLeave()) return
    setBrowsingTemplates(false)
    setEditing(false)
    setPage(null)
    setSelectedId(null)
    setDraft(template)
    setDraftToken((n) => n + 1)
    setCreating(true)
  }

  const backToList = () => {
    if (!mayLeave()) return
    setCreating(false)
    setEditing(false)
    setSelectedId(null)
    setPage(null)
  }

  return {
    creating,
    setCreating,
    createParentId,
    createPageType,
    draft,
    draftToken,
    browsingTemplates,
    setBrowsingTemplates,
    leaveGuard,
    mayLeave,
    handleSaved,
    handleStored,
    startCreate,
    cancelCreate,
    applyTemplate,
    backToList,
  }
}
