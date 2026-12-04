import {
  useState,
  useEffect,
  useRef,
  useCallback,
  type CSSProperties,
  type DragEvent,
  type ReactElement,
} from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  LuPlus,
  LuSearch,
  LuPencil,
  LuTrash2,
  LuArrowLeft,
  LuFileText,
  LuUpload,
  LuChevronRight,
  LuChevronDown,
  LuListMusic,
  LuLayoutTemplate,
  LuEyeOff,
  LuEye,
  LuUser,
  LuX,
  LuMap,
  LuMapPin,
} from 'react-icons/lu'
import { campaigns, type ApiError, type Schema } from '../../api'
import { useAudioPlayer } from '../../context/AudioPlayerContext'
import { useAuth } from '../../context/AuthContext'
import { draftKey, hasDraft } from '../../utils/noteDrafts'
import useIsMobile from '../../hooks/useIsMobile'
import useCollapsedSet from '../../hooks/useCollapsedSet'
import Spinner from '../Spinner'
import LoadError from '../LoadError'
import WikiMarkdown from './WikiMarkdown'
import WikiImportModal from './WikiImportModal'
import WikiExportMenu from './WikiExportMenu'
import WikiTemplateModal from './WikiTemplateModal'
import IconPicker from './IconPicker'
import { CampaignIcon } from './campaignIcons'
import { resolveIconColor } from './iconColors'
import DraftNotice from './DraftNotice'
import VisibilityBadge from './VisibilityBadge'
import VisibilityEditor from './VisibilityEditor'
import RowVisibilityControl from './RowVisibilityControl'
import RecoverablePageEditor from './RecoverablePageEditor'
import type { LeaveGuard } from './useLeaveGuard'
import type { StoredPage } from './usePageSaver'
import WikiBulkActionDialog from './WikiBulkActionDialog'
import WikiMapView from './wikiMap/WikiMapView'
import useFillViewport from './useFillViewport'
import useResizableWidth from './useResizableWidth'
import { headingDomId } from './wikiHeadings'
import { defaultCollapsedParents, descendantIds, ghostBtn, goldBtn } from './wikiShared'

type Campaign = Schema<'CampaignOut'>
type WikiPage = Schema<'WikiPageListItem'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>
type DropWhere = 'before' | 'after' | 'inside'
type ExportFormat = Parameters<typeof campaigns.exportWiki>[1]

// Ordered list of [[audio:ID]] embed ids in a note body, used for "play all".
// No `[[` inside, as with LINK_RE in WikiMarkdown.tsx.
const AUDIO_EMBED_RE = /\[\[audio:((?:[^\]|[]|\[(?!\[))+?)(?:\|(?:[^\][]|\[(?!\[))+)?\]\]/g
function extractAudioEmbedIds(body: string | null | undefined): string[] {
  if (!body) return []
  return Array.from(body.matchAll(AUDIO_EMBED_RE), (m) => m[1].trim()).filter(Boolean)
}

interface WikiViewProps {
  campaign: Campaign
  isOwner: boolean
  onViewingNoteChange?: (viewingNote: boolean) => void
}

export default function WikiView({ campaign, isOwner, onViewingNoteChange }: WikiViewProps) {
  const { t } = useTranslation()
  const { playQueue } = useAudioPlayer()
  const userId = useAuth()?.user?.id
  const isMobile = useIsMobile()
  const [pages, setPages] = useState<WikiPage[] | null>(null)
  // The list could not be fetched; shown in place of the tree until it can.
  const [listFailed, setListFailed] = useState(false)
  // The open note lives in the URL (`?note=<id>`) so a note is linkable: it can
  // be opened in a new tab, bookmarked, and shared (issue #313). The param is
  // the single source of truth — there is no mirrored state to drift from it.
  const [searchParams, setSearchParams] = useSearchParams()
  const selectedId = searchParams.get('note')
  // Same contract as a useState setter, including the functional-updater form,
  // so every existing call site is unchanged. Replaces history entries rather
  // than pushing: clicking through the sidebar shouldn't bury the page the user
  // arrived from under one back-step per note.
  const setSelectedId = useCallback(
    (next: string | null | ((current: string | null) => string | null)) => {
      setSearchParams(
        (prev) => {
          const current = prev.get('note')
          const value = typeof next === 'function' ? next(current) : next
          if (value === current) return prev
          const params = new URLSearchParams(prev)
          if (value) params.set('note', value)
          else params.delete('note')
          return params
        },
        { replace: true }
      )
    },
    [setSearchParams]
  )
  // URL for a note, used by the note-linking controls below (sidebar rows,
  // backlink chips), which are real links so middle click / ctrl-click opens a
  // note in its own tab (issue #313). Built from the notes route rather than
  // the live location so it is correct no matter which note is currently open.
  const noteHref = useCallback(
    (id: string) => `/campaigns/${campaign.id}/notes?note=${encodeURIComponent(id)}`,
    [campaign.id]
  )
  const [page, setPage] = useState<WikiPageDetail | null>(null)
  const [editing, setEditing] = useState(false)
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
  const [query, setQuery] = useState('')
  // Sidebar filters. Deliberately plain state rather than saved filters: these
  // are a "what am I looking at right now" toggle, not a stored view.
  const [onlyMine, setOnlyMine] = useState(false)
  const [showHidden, setShowHidden] = useState(false)
  // Ctrl/Cmd-click multiselect over the tree, for exporting or clearing a subset
  // of notes. Empty set = not in multiselect mode.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())
  const [bulkOpen, setBulkOpen] = useState(false)
  const [importing, setImporting] = useState(false)
  const [browsingTemplates, setBrowsingTemplates] = useState(false)
  // Heading a [[Page:#Heading]] link asked for, pending the target page loading.
  const [pendingHeading, setPendingHeading] = useState<string | null>(null)
  // Ids of parent pages whose children are collapsed in the sidebar tree,
  // persisted per campaign (per browser) so the choice survives navigation.
  // Until the user toggles one, a long wiki starts with every parent collapsed
  // except the open note's ancestors, so the note stays visible in the tree.
  const [collapsed, setCollapsed] = useCollapsedSet(
    `grimoire_wiki_collapsed_${campaign.id}`,
    defaultCollapsedParents(pages, selectedId),
    { storage: 'local' }
  )
  const dragId = useRef<string | null>(null)
  // Size the two-pane row to the viewport so the page tree scrolls in its own
  // container instead of riding the window scroll with the note (#288). On
  // phones the tree and the note swap full-screen, so the page flow is left
  // alone — there the list is the whole screen and scrolls on its own already.
  // It stays sized while the editor is open: a long tree would otherwise scroll
  // the window, and the editor's Save button with it (#1046).
  const rowRef = useRef<HTMLDivElement>(null)
  const fillHeight = useFillViewport(rowRef, {
    enabled: !isMobile,
    // The row replaces a loading spinner, so there's nothing to measure until
    // the page list has arrived.
    ready: pages !== null,
    min: 320,
  })
  // Sidebar width, dragged from the divider between the panes and remembered
  // for the session. Per campaign, so a wiki with deep page trees can keep a
  // wider list than one with short titles.
  const {
    width: sidebarWidth,
    dragging: resizing,
    handleProps: resizeHandleProps,
  } = useResizableWidth(`grimoire_wiki_sidebar_w_${campaign.id}`, { initial: 240 })
  // Live drop indicator: { id, where: 'before' | 'after' | 'inside' }.
  const [dropTarget, setDropTarget] = useState<{ id: string; where: DropWhere } | null>(null)
  // Id of the tree row under the cursor — drives the hover-only row controls
  // (add-subpage, and the visibility glyph on fully-visible pages).
  const [hoveredRow, setHoveredRow] = useState<string | null>(null)
  // Spoken outcome of a keyboard reorder ("Moved Lore to position 2 of 5").
  const [treeStatus, setTreeStatus] = useState('')
  // The page a keyboard reorder just moved. Its row re-renders in a new place
  // once the list reloads, so focus is put back on it then.
  const refocusAfterMove = useRef<string | null>(null)
  useEffect(() => {
    const id = refocusAfterMove.current
    if (!id || !pages) return
    refocusAfterMove.current = null
    document.querySelector<HTMLElement>(`[data-wiki-page-link="${CSS.escape(id)}"]`)?.focus()
  }, [pages])

  // Importing writes pages into the campaign, so it needs manage rights and a
  // campaign that isn't frozen. Exporting only reads and stays available to all.
  const canImport = isOwner && !campaign.is_archived

  // A personal campaign has exactly one member, which removes the premise
  // behind a whole cluster of controls rather than just disabling them:
  //
  //  - visibility levels ask "who else can see this", and there is no one else;
  //    the server stores every page as "gm" (author-only) whatever is sent.
  //  - "My notes" filters to the pages you wrote, which is all of them.
  //  - hiding, and the "Hidden" filter that pairs with it, exist so one person
  //    can put someone else's notes out of their own way. Here the only notes
  //    to hide would be your own, and deleting is already available for those.
  //
  // All of it is hidden outright — a control that can only ever do nothing is
  // worse than absent.
  const isSharedCampaign = !!campaign.is_gm_campaign

  // How a failed write is reported here: the server's message, in an alert.
  const reportError = (e: unknown) => alert((e as ApiError).message)

  const exportWiki = async (format: ExportFormat) => {
    try {
      await campaigns.exportWiki(campaign.id, format)
    } catch (e) {
      reportError(e)
    }
  }

  const toggleCollapse = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  // Kept identity-stable (the current selection is read through the state
  // updater rather than closed over) because it feeds `openPage`, which reaches
  // the memoized ReactMarkdown component map in WikiMarkdown — see the note
  // there. `isMobile` is read via a ref for the same reason.
  const isMobileRef = useRef(isMobile)
  isMobileRef.current = isMobile
  // The filters feed the request rather than being applied client-side, so the
  // list the server sends is exactly what the tree shows. Read through refs for
  // the same identity-stability reason as `isMobile` above.
  const filtersRef = useRef({ mine: onlyMine, includeHidden: showHidden })
  filtersRef.current = { mine: onlyMine, includeHidden: showHidden }
  const loadList = useCallback(
    (selectId?: string | null) => {
      campaigns
        .listWikiPages(campaign.id, filtersRef.current)
        .then((list) => {
          setListFailed(false)
          setPages(list)
          setSelectedId((current) => {
            if (selectId) return selectId
            // Desktop auto-opens the first page so the pane isn't empty. On mobile the
            // tree and note swap full-screen, so auto-opening would drop the user into
            // a note instead of the page list — land them on the list instead.
            if (list.length && !current && !isMobileRef.current) return list[0].id
            return current
          })
        })
        // A list already on screen stays; only a first load that fails has
        // nothing to show, and says so instead of spinning.
        .catch(() => setListFailed(true))
    },
    // setSelectedId is itself memoized on the (stable) setSearchParams, so
    // listing it here doesn't cost this callback its identity stability.
    [campaign.id, setSelectedId]
  )

  useEffect(() => {
    loadList()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [campaign.id])

  // Re-fetch when a filter changes. Separate from the mount effect so switching
  // campaigns and toggling a filter don't have to share one dependency list.
  const firstFilterRun = useRef(true)
  useEffect(() => {
    if (firstFilterRun.current) {
      firstFilterRun.current = false
      return
    }
    loadList()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onlyMine, showHidden])

  useEffect(() => {
    if (!selectedId) {
      setPage(null)
      return
    }
    setEditing(false)
    // Switching notes (or campaigns) before the last request answers would let
    // a slow response for the old note land after the new one, showing it under
    // the new selection - and saving to it (issue #705). Drop any response the
    // selection has since moved past.
    let ignore = false
    campaigns
      .getWikiPage(campaign.id, selectedId)
      .then((loaded) => {
        if (!ignore) setPage(loaded)
      })
      .catch(() => {
        if (!ignore) setPage(null)
      })
    return () => {
      ignore = true
    }
  }, [campaign.id, selectedId])

  // Tell the parent when the note pane is shown full-screen on mobile, so it can
  // hide its own header (campaign title / back-to-overview) and give the note the
  // whole screen. Only meaningful on mobile; desktop shows both panes.
  const viewingNoteOnMobile = isMobile && (creating || editing || !!page)
  useEffect(() => {
    onViewingNoteChange?.(viewingNoteOnMobile)
  }, [viewingNoteOnMobile, onViewingNoteChange])

  // Follow a [[link]]. WikiMarkdown has already resolved the target page (by id
  // when the link is pinned, else by title); a null target means it isn't visible
  // to this user or doesn't exist yet, so we refresh in case the list is stale.
  // `heading` is the link's :#Heading suffix — held until the target page's body
  // has rendered, then scrolled to by the effect below.
  //
  // Memoized because it reaches WikiMarkdown, where it feeds the memoized
  // ReactMarkdown component map. A new identity here rebuilds that map, which
  // remounts every embed in the note — resetting the book title an EmbedCard
  // has fetched back to the generic label. Any parent re-render (hovering a
  // sidebar row) would otherwise make the titles flicker.
  const openPage = useCallback(
    (target: { id: string } | null, heading?: string | null) => {
      if (!target) {
        loadList()
        return
      }
      setPendingHeading(heading || null)
      setSelectedId(target.id)
    },
    [loadList, setSelectedId]
  )

  // Scroll to the heading a cross-page [[Page:#Heading]] link asked for, once the
  // destination body is on screen. Cleared after one attempt so it doesn't fire
  // again on an unrelated re-render.
  useEffect(() => {
    if (!pendingHeading || !page) return
    const id = headingDomId(pendingHeading)
    // Wait a frame so ReactMarkdown has committed the heading elements.
    const raf = requestAnimationFrame(() => {
      document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
      setPendingHeading(null)
    })
    return () => cancelAnimationFrame(raf)
  }, [pendingHeading, page])

  const handleSaved = (saved: { id: string }) => {
    setCreating(false)
    setDraft(null)
    setEditing(false)
    loadList(saved.id)
    setSelectedId(saved.id)
    campaigns.getWikiPage(campaign.id, saved.id).then(setPage).catch(reportError)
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
      .listWikiPages(campaign.id, filtersRef.current)
      .then(setPages)
      .catch(() => {})
  }

  // Asks before the buttons here close an editor with unsaved changes.
  const leaveGuard = useRef<LeaveGuard | null>(null)
  const mayLeave = () => leaveGuard.current?.() ?? true

  const handleDelete = async () => {
    if (!page || !confirm(t('wiki.deleteConfirm', { title: page.title }))) return
    try {
      await campaigns.deleteWikiPage(campaign.id, page.id)
    } catch (e) {
      // Nothing was deleted, so the note stays open as it was.
      reportError(e)
      return
    }
    setSelectedId(null)
    setPage(null)
    loadList()
  }

  // --- Per-user hiding ---
  // Hiding is available on any note the user can see, including ones they can
  // neither edit nor delete — it only affects their own view.
  const toggleHidden = async (p: Pick<WikiPage, 'id' | 'is_hidden'>) => {
    try {
      if (p.is_hidden) await campaigns.unhideWikiPage(campaign.id, p.id)
      else await campaigns.hideWikiPage(campaign.id, p.id)
    } catch (e) {
      reportError(e)
      return
    }
    // A note that has just been hidden leaves the list unless hidden notes are
    // being shown, so don't try to keep it selected.
    const keep = p.is_hidden || showHidden ? selectedId : null
    if (!keep && page?.id === p.id) {
      setSelectedId(null)
      setPage(null)
    }
    loadList(keep || undefined)
  }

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
  // authored are deleted, the rest can only be hidden. Hiding a parent takes its
  // children with it, so those are counted for the warning too.
  const selectedPages = pages ? pages.filter((p) => selectedIds.has(p.id)) : []
  const toDelete = selectedPages.filter((p) => p.can_delete)
  const toHide = selectedPages.filter((p) => !p.can_delete && !p.is_hidden)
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
        await campaigns.deleteWikiPage(campaign.id, p.id)
        done.add(p.id)
      }
      for (const p of toHide) {
        await campaigns.hideWikiPage(campaign.id, p.id)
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

  // Quick icon/tint change without entering the full editor. Updates the list
  // (and the open page, if it's the one changed) so the change shows immediately.
  const patchPage = async (
    pageId: string,
    patch: Pick<Schema<'WikiPageUpdate'>, 'icon' | 'icon_color'>
  ) => {
    try {
      await campaigns.updateWikiPage(campaign.id, pageId, patch)
    } catch (e) {
      reportError(e)
      return
    }
    loadList(selectedId)
    if (page?.id === pageId) setPage((p) => (p ? { ...p, ...patch } : p))
  }
  const changeIcon = (pageId: string, icon: string | null) =>
    void patchPage(pageId, { icon: icon || '' })
  const changeIconColor = (pageId: string, iconColor: string | null) =>
    void patchPage(pageId, { icon_color: iconColor || '' })

  // Change a page's visibility from its row glyph or the header badge. Switching
  // away from "members" clears the share list to mirror PageEditor's save
  // behaviour.
  const changePageVisibility = async (pageId: string, visibility: string) => {
    const payload: Schema<'WikiPageUpdate'> = { visibility }
    if (visibility !== 'members') {
      payload.shared_user_ids = []
      payload.shared_write_user_ids = []
    }
    try {
      await campaigns.updateWikiPage(campaign.id, pageId, payload)
    } catch (e) {
      reportError(e)
      return
    }
    if (page?.id === pageId) {
      setPage((p) =>
        p
          ? {
              ...p,
              visibility,
              shared_user_ids: visibility === 'members' ? p.shared_user_ids : [],
              shared_write_user_ids: visibility === 'members' ? p.shared_write_user_ids : [],
            }
          : p
      )
    }
    loadList(selectedId)
  }
  const changeVisibility = (visibility: string) => {
    if (page) void changePageVisibility(page.id, visibility)
  }

  // Set who can read and who can edit the open Private page. Write implies
  // read, which the server also enforces.
  const changeShares = async (sharedIds: string[], writeIds: string[]) => {
    if (!page) return
    try {
      await campaigns.updateWikiPage(campaign.id, page.id, {
        shared_user_ids: sharedIds,
        shared_write_user_ids: writeIds,
      })
    } catch (e) {
      reportError(e)
      return
    }
    setPage((p) => (p ? { ...p, shared_user_ids: sharedIds, shared_write_user_ids: writeIds } : p))
  }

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

  // The pages in their current sidebar display order (depth-first, siblings by
  // sort_order then title) — the basis for computing a new manual order on drop.
  const orderedSiblings = (parentId: string | null): WikiPage[] =>
    (pages ?? [])
      .filter((p) => (p.parent_id || null) === (parentId || null))
      .sort(
        (a, b) =>
          (a.sort_order || 0) - (b.sort_order || 0) || (a.title || '').localeCompare(b.title || '')
      )

  // Depth-first walk producing the full ordered id list, used as the payload for
  // the reorder endpoint (sort_order is global, so we persist the whole order).
  const flattenOrder = (siblingsByParent: (parentId: string | null) => WikiPage[]) => {
    const out: string[] = []
    const walk = (parentId: string | null) => {
      for (const p of siblingsByParent(parentId)) {
        out.push(p.id)
        walk(p.id)
      }
    }
    walk(null)
    return out
  }

  // --- Drag to reorder / reparent pages (owner only) ---
  const onPageDragStart = (e: DragEvent<HTMLDivElement>, id: string) => {
    dragId.current = id
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
  }

  // Classify the pointer within a row: top/bottom thirds reorder as a sibling
  // before/after the target; the middle third nests under it.
  const dropZone = (e: DragEvent<HTMLDivElement>): DropWhere => {
    const r = e.currentTarget.getBoundingClientRect()
    const y = e.clientY - r.top
    if (y < r.height / 3) return 'before'
    if (y > (r.height * 2) / 3) return 'after'
    return 'inside'
  }

  const onPageDragOver = (e: DragEvent<HTMLDivElement>, target: WikiPage) => {
    e.preventDefault()
    const id = dragId.current
    if (!id || id === target.id) return
    setDropTarget({ id: target.id, where: dropZone(e) })
  }

  // Drop onto the top-level zone: move the dragged page to the root (end of list).
  const onDropOnRoot = async () => {
    const id = dragId.current
    dragId.current = null
    setDropTarget(null)
    if (!id) return
    const dragged = pages?.find((p) => p.id === id)
    if (!dragged) return
    try {
      if (dragged.parent_id) {
        await campaigns.updateWikiPage(campaign.id, id, { parent_id: '' })
      }
      // Reorder to the end of the root list.
      const order = flattenOrder((pid) =>
        orderedSiblings(pid)
          .filter((p) => p.id !== id)
          .concat(pid === null ? [dragged] : [])
      )
      await campaigns.reorderWikiPages(campaign.id, order)
    } catch (e) {
      reportError(e)
    }
    // Reload either way: a move that failed after re-parenting has still
    // changed the tree, and the sidebar should show what the server holds.
    loadList()
  }

  // Drop onto a page: nest under it (middle) or place as a sibling before/after.
  // No-op if it would create a cycle (the server guards too).
  const onDropOnPage = async (e: DragEvent<HTMLDivElement>, target: WikiPage) => {
    e.preventDefault()
    e.stopPropagation()
    const id = dragId.current
    dragId.current = null
    const where = dropTarget?.where || 'inside'
    setDropTarget(null)
    if (!id) return
    try {
      await movePage(id, target, where)
    } catch (e) {
      reportError(e)
      // movePage reloads only on success; a half-done move needs it too.
      loadList()
    }
  }

  // Put page `id` before, after or inside `target`, as a drop does. Shared with
  // the keyboard reorder (Alt+Up / Alt+Down on a tree row) below.
  const movePage = async (id: string, target: WikiPage, where: DropWhere) => {
    if (id === target.id) return
    if (descendantIds(id, pages!).has(target.id)) return
    const dragged = pages?.find((p) => p.id === id)
    if (!dragged) return

    if (where === 'inside') {
      if ((dragged.parent_id || null) !== target.id) {
        await campaigns.updateWikiPage(campaign.id, id, { parent_id: target.id })
      }
      loadList()
      return
    }

    // Sibling reorder: adopt the target's parent, then sit just before/after it.
    const newParent = target.parent_id || null
    if ((dragged.parent_id || null) !== newParent) {
      await campaigns.updateWikiPage(campaign.id, id, { parent_id: newParent || '' })
    }
    const movedDragged = { ...dragged, parent_id: newParent }
    const order = flattenOrder((pid) => {
      const sibs = orderedSiblings(pid).filter((p) => p.id !== id)
      if (pid !== newParent) return sibs
      const idx = sibs.findIndex((p) => p.id === target.id)
      const at = where === 'before' ? idx : idx + 1
      return [...sibs.slice(0, at), movedDragged, ...sibs.slice(at)]
    })
    await campaigns.reorderWikiPages(campaign.id, order)
    loadList()
  }

  // The keyboard alternative to dragging a row: Alt+Up / Alt+Down swaps a page
  // with the sibling before or after it. Nesting is changed in the editor's
  // Parent field, which needs no drag either.
  const moveWithKeyboard = async (p: WikiPage, dir: -1 | 1) => {
    const sibs = orderedSiblings(p.parent_id || null)
    const index = sibs.findIndex((s) => s.id === p.id)
    const target = sibs[index + dir]
    if (index === -1 || !target) return
    refocusAfterMove.current = p.id
    try {
      await movePage(p.id, target, dir < 0 ? 'before' : 'after')
    } catch (e) {
      refocusAfterMove.current = null
      reportError(e)
      loadList()
      return
    }
    setTreeStatus(
      t('a11y.campaignNotes.movedTo', {
        name: p.title,
        position: index + dir + 1,
        total: sibs.length,
      })
    )
  }

  if (pages === null)
    return listFailed ? (
      <LoadError onRetry={() => loadList()} />
    ) : (
      <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}>
        <Spinner size={24} />
      </div>
    )

  const searching = !!query.trim()
  const matches = searching
    ? pages.filter((p) => p.title.toLowerCase().includes(query.trim().toLowerCase()))
    : pages

  // Build the child lookup for the tree. While searching we flatten to the matching
  // rows (a filtered tree would hide parents of matches), so the list stays useful.
  const childrenOf: Record<string, WikiPage[]> = {}
  for (const p of pages) (childrenOf[p.parent_id || '__root__'] ||= []).push(p)
  const idSet = new Set(pages.map((p) => p.id))
  // A page whose parent_id points nowhere (e.g. its parent was filtered out by
  // visibility) is treated as a root so it never disappears.
  const rootKey = (p: WikiPage) =>
    p.parent_id && idSet.has(p.parent_id) ? p.parent_id : '__root__'
  const roots = pages.filter((p) => rootKey(p) === '__root__')

  const renderRow = (p: WikiPage, depth: number, flat = false): ReactElement => {
    const active = p.id === selectedId && !creating
    // In the flat search view, nesting and chevrons are suppressed.
    const kids = flat ? [] : (childrenOf[p.id] || []).filter((c) => idSet.has(c.id))
    const hasKids = kids.length > 0
    const isCollapsed = collapsed.has(p.id)
    // Reordering is a write, so it follows edit permission rather than campaign
    // ownership — a player may rearrange their own notes and any public one.
    // Only applies in the nested tree, not the flattened search view, and is
    // suspended while a multiselect is active so a drag can't fight the
    // selection.
    const canDrag = p.can_edit && !flat && !multiSelecting
    const indicator = dropTarget?.id === p.id ? dropTarget.where : null
    const hovered = hoveredRow === p.id
    const selected = selectedIds.has(p.id)
    // Restricted pages read slightly dimmer than fully-visible ones, so limited
    // access is legible without relying on the icon's colour. A hidden note (only
    // on screen when "Hidden" is toggled on) is dimmer still.
    // Dimming marks a page as *less visible than its neighbours*, which only
    // says anything when the levels differ. In a personal campaign every page is
    // author-only, so this would dim the entire tree for no information.
    const restricted = isSharedCampaign && p.visibility !== 'group'
    return (
      <li key={p.id}>
        <div
          draggable={canDrag}
          onDragStart={(e) => onPageDragStart(e, p.id)}
          onDragOver={canDrag ? (e) => onPageDragOver(e, p) : undefined}
          onDragLeave={canDrag ? () => setDropTarget(null) : undefined}
          onDrop={canDrag ? (e) => void onDropOnPage(e, p) : undefined}
          onMouseEnter={() => setHoveredRow(p.id)}
          onMouseLeave={() => setHoveredRow((id) => (id === p.id ? null : id))}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            width: '100%',
            padding: '7px 10px',
            paddingLeft: 10 + depth * 14,
            // A multiselected row is highlighted in gold so the selection reads
            // as a distinct state from the single open note.
            background: selected
              ? 'var(--bg-card-hover)'
              : indicator === 'inside' || active
                ? 'var(--bg-card)'
                : 'transparent',
            borderLeft: selected
              ? '1px solid var(--gold)'
              : active
                ? '1px solid var(--border)'
                : '1px solid transparent',
            borderRight: selected
              ? '1px solid var(--gold)'
              : active
                ? '1px solid var(--border)'
                : '1px solid transparent',
            borderTop:
              indicator === 'before'
                ? '2px solid var(--gold)'
                : selected
                  ? '1px solid var(--gold)'
                  : active
                    ? '1px solid var(--border)'
                    : '1px solid transparent',
            borderBottom:
              indicator === 'after'
                ? '2px solid var(--gold)'
                : selected
                  ? '1px solid var(--gold)'
                  : active
                    ? '1px solid var(--border)'
                    : '1px solid transparent',
            borderRadius: 8,
            color: active || selected ? 'var(--text)' : 'var(--text-dim)',
            // A hidden note stays legible but visibly set aside.
            opacity: p.is_hidden ? 0.55 : 1,
            cursor: canDrag ? 'grab' : 'pointer',
            fontSize: 13,
            boxSizing: 'border-box',
          }}
        >
          {/* Expand/collapse chevron, or a spacer to keep rows aligned. */}
          {hasKids ? (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                toggleCollapse(p.id)
              }}
              // Named for the page whose subpages it shows; the state is said
              // once, by aria-expanded.
              aria-label={t('a11y.campaignNotes.subpagesOf', { title: p.title })}
              aria-expanded={!isCollapsed}
              style={{
                flexShrink: 0,
                display: 'inline-flex',
                background: 'none',
                border: 'none',
                padding: 0,
                cursor: 'pointer',
                color: 'var(--text-muted)',
              }}
            >
              {isCollapsed ? <LuChevronRight size={13} /> : <LuChevronDown size={13} />}
            </button>
          ) : (
            <span style={{ flexShrink: 0, width: 13 }} aria-hidden="true" />
          )}
          {/* The icon is its own popover control on editable rows; the wrapper is
              non-draggable and stops propagation so grabbing or clicking the icon
              doesn't start a drag or select the row. */}
          {p.can_edit ? (
            <div
              draggable={false}
              onDragStart={(e) => e.stopPropagation()}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => e.stopPropagation()}
              style={{ flexShrink: 0, display: 'inline-flex' }}
            >
              <IconPicker
                value={p.icon}
                onChange={(icon) => changeIcon(p.id, icon)}
                color={p.icon_color}
                onColorChange={(c) => changeIconColor(p.id, c)}
                fallback={
                  p.page_type === 'map' ? (
                    <LuMap size={14} aria-hidden="true" />
                  ) : (
                    <LuFileText size={14} aria-hidden="true" />
                  )
                }
                ariaLabel={t('wiki.iconLabel')}
                compact
              />
            </div>
          ) : (
            <CampaignIcon
              name={p.icon}
              fallback={p.page_type === 'map' ? LuMap : LuFileText}
              size={12}
              style={{ flexShrink: 0, color: resolveIconColor(p.icon_color) }}
            />
          )}
          {/* A real link (selecting a note is a `?note=` URL change), so middle
              click opens it in a new tab (issue #313). `replace` matches
              setSelectedId, so browsing notes doesn't pile up history. A plain
              click also abandons any in-progress create.

              Ctrl/Cmd-click is claimed for multiselect, which costs the
              open-in-new-tab shortcut on this control — middle click still does
              it, and the selection is what that modifier is for in a list like
              this. */}
          <Link
            to={noteHref(p.id)}
            replace
            data-wiki-page-link={p.id}
            aria-current={active ? 'page' : undefined}
            aria-describedby={canDrag ? 'wiki-reorder-hint' : undefined}
            onKeyDown={
              canDrag
                ? (e) => {
                    if (!e.altKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return
                    e.preventDefault()
                    void moveWithKeyboard(p, e.key === 'ArrowUp' ? -1 : 1)
                  }
                : undefined
            }
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey) {
                e.preventDefault()
                toggleSelected(p.id)
                return
              }
              // A plain click in multiselect mode leaves it, so the user isn't
              // stuck having to find the Clear button.
              if (multiSelecting) clearSelection()
              // The new page being written, already saved: its link goes nowhere,
              // so this click is what closes the editor.
              if (creating && p.id === selectedId && !mayLeave()) {
                e.preventDefault()
                return
              }
              setCreating(false)
            }}
            style={{
              flex: 1,
              minWidth: 0,
              textAlign: 'left',
              color: 'inherit',
              opacity: restricted && !active ? 0.72 : 1,
              cursor: 'pointer',
              font: 'inherit',
              textDecoration: 'none',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {p.title}
          </Link>
          {/* Adding a subpage writes under this one, so it needs write access to
              it — the server enforces the same rule (issue #232). */}
          {p.can_edit && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                startCreate(p.id)
              }}
              onFocus={() => setHoveredRow(p.id)}
              aria-label={t('a11y.campaignNotes.addSubpageTo', { title: p.title })}
              title={t('wiki.addSubpage')}
              className="reveal-on-focus"
              style={{
                flexShrink: 0,
                display: 'inline-flex',
                background: 'none',
                border: 'none',
                padding: 0,
                cursor: 'pointer',
                color: 'var(--text-muted)',
                // Hover-only, to keep the resting list uncluttered. Kept in the
                // layout (not unmounted) so rows don't reflow on hover.
                opacity: hovered ? 1 : 0,
                transition: 'opacity 120ms ease',
              }}
            >
              <LuPlus size={13} />
            </button>
          )}
          {/* Hide/unhide — available on every note the user can see, since it
              only affects their own view. Hover-only like the add button. Absent
              in a personal campaign, where the only notes to hide are your own
              and deleting already covers that. */}
          {isSharedCampaign && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                void toggleHidden(p)
              }}
              onFocus={() => setHoveredRow(p.id)}
              aria-label={`${t(p.is_hidden ? 'wiki.unhide' : 'wiki.hide')}: ${p.title}`}
              title={t(p.is_hidden ? 'wiki.unhideTitle' : 'wiki.hideTitle')}
              className="reveal-on-focus"
              style={{
                flexShrink: 0,
                display: 'inline-flex',
                background: 'none',
                border: 'none',
                padding: 0,
                cursor: 'pointer',
                color: 'var(--text-muted)',
                opacity: hovered || p.is_hidden ? 1 : 0,
                transition: 'opacity 120ms ease',
              }}
            >
              {p.is_hidden ? <LuEye size={13} /> : <LuEyeOff size={13} />}
            </button>
          )}
          {/* Visibility lives at the far right of the row. */}
          {/* The author-only level only ever appears on your own pages — that's
              what it means — so the label follows whether *you* are the GM.
              Absent entirely in a personal campaign, where there is nobody to
              distinguish a level from. */}
          {isSharedCampaign && (
            <RowVisibilityControl
              visibility={p.visibility}
              isMine={p.is_mine}
              authorIsGm={isOwner}
              rowHovered={hovered}
              onSetVisibility={(v: string) => void changePageVisibility(p.id, v)}
            />
          )}
        </div>
        {hasKids && !isCollapsed && (
          <ul role="list" style={{ ...treeList, marginTop: 2 }}>
            {kids.map((c) => renderRow(c, depth + 1))}
          </ul>
        )}
      </li>
    )
  }

  // On phones the tree and note can't share a row (the note ends up ~50px wide),
  // so we swap between them full-screen: show the tree until a page is opened
  // (or a create/edit starts), then show only the note with a "Pages" button
  // back to the list. On desktop both panes render side by side as before.
  const showMainOnMobile = creating || editing || !!page
  const showList = !isMobile || !showMainOnMobile
  const showMain = !isMobile || showMainOnMobile
  const backToList = () => {
    if (!mayLeave()) return
    setCreating(false)
    setEditing(false)
    setSelectedId(null)
    setPage(null)
  }

  return (
    <div
      ref={rowRef}
      style={{
        display: 'flex',
        // The divider carries its own spacing, so the row gap closes up on
        // desktop and the drag target sits between the panes.
        gap: isMobile ? 20 : 0,
        alignItems: 'flex-start',
        // While dragging, keep the pointer's cursor and stop the drag from
        // selecting the page titles it sweeps across.
        cursor: resizing ? 'col-resize' : undefined,
        userSelect: resizing ? 'none' : undefined,
        // Filling the viewport is what lets each pane own its scroll: neither
        // the tree nor the note can move the window, so they stop dragging each
        // other around. Falls back to the original page flow when there isn't
        // room (short window, mobile).
        height: fillHeight ?? undefined,
        minHeight: 0,
      }}
    >
      {/* Page list. New Page and search stay pinned at the top, the tree scrolls
          in the middle, and import/export sit at the bottom of the column. */}
      <div
        style={{
          flex: isMobile ? '1 1 auto' : `0 0 ${sidebarWidth}px`,
          maxWidth: isMobile ? '100%' : sidebarWidth,
          width: isMobile ? '100%' : undefined,
          display: showList ? 'flex' : 'none',
          flexDirection: 'column',
          height: fillHeight ? '100%' : undefined,
          minHeight: 0,
        }}
      >
        <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexShrink: 0 }}>
          <button
            onClick={() => startCreate('')}
            style={{ ...goldBtn, flex: 1, justifyContent: 'center' }}
          >
            <LuPlus size={14} /> {t('wiki.newPage')}
          </button>
          {/* A page built around a map, with pins linking to other pages. */}
          <button
            onClick={() => startCreate('', 'map')}
            aria-label={t('wikiMap.newMapPage')}
            title={t('wikiMap.newMapPage')}
            style={{ ...ghostBtn, justifyContent: 'center', padding: '7px 10px' }}
          >
            <LuMap size={14} />
          </button>
        </div>

        {!creating && hasDraft(draftKey(userId, campaign.id, null)) && (
          <DraftNotice message={t('wiki.draft.newPage')} onReview={() => startCreate()} />
        )}

        <div style={{ position: 'relative', marginBottom: 10, flexShrink: 0 }}>
          <LuSearch
            size={13}
            style={{
              position: 'absolute',
              left: 9,
              top: '50%',
              transform: 'translateY(-50%)',
              color: 'var(--text-muted)',
            }}
          />
          <input
            type="search"
            autoComplete="off"
            aria-label={t('wiki.searchPlaceholder')}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('wiki.searchPlaceholder')}
            style={{
              width: '100%',
              padding: '6px 8px 6px 28px',
              background: 'var(--bg-deep)',
              border: '1px solid var(--border-control)',
              borderRadius: 8,
              color: 'var(--text)',
              fontSize: 13,
              boxSizing: 'border-box',
            }}
          />
        </div>

        {/* Filters. Plain toggles rather than saved filters — they answer "what
            am I looking at right now", and are not meant to persist. Both are
            about telling your notes apart from other people's, so neither has
            anything to say in a personal campaign. */}
        {isSharedCampaign && (
          <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexShrink: 0 }}>
            <button
              type="button"
              onClick={() => setOnlyMine((v) => !v)}
              aria-pressed={onlyMine}
              title={t('wiki.filterMineTitle')}
              style={filterChip(onlyMine)}
            >
              <LuUser size={12} /> {t('wiki.filterMine')}
            </button>
            <button
              type="button"
              onClick={() => setShowHidden((v) => !v)}
              aria-pressed={showHidden}
              title={t('wiki.filterHiddenTitle')}
              style={filterChip(showHidden)}
            >
              <LuEyeOff size={12} /> {t('wiki.filterHidden')}
            </button>
          </div>
        )}

        {/* Multiselect summary — only present while a selection exists. */}
        {multiSelecting && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              marginBottom: 10,
              flexShrink: 0,
              fontSize: 12,
              color: 'var(--text-dim)',
            }}
          >
            <span role="status" style={{ flex: 1 }}>
              {t('wiki.selectedCount', { count: selectedIds.size })}
            </span>
            <button
              type="button"
              onClick={clearSelection}
              aria-label={t('wiki.clearSelection')}
              title={t('wiki.clearSelection')}
              style={{
                display: 'inline-flex',
                background: 'none',
                border: 'none',
                padding: 0,
                cursor: 'pointer',
                color: 'var(--text-muted)',
              }}
            >
              <LuX size={13} />
            </button>
          </div>
        )}

        {/* The scrolling region. It owns the leftover height, so a long tree
            scrolls here rather than moving the note — and the scroll position
            survives selecting a different page, since this element stays
            mounted across the re-render. */}
        {/* Instructions for the keyboard reorder, read with each movable row. */}
        <p id="wiki-reorder-hint" className="sr-only">
          {t('a11y.campaignNotes.reorderHint')}
        </p>
        <div role="status" className="sr-only">
          {treeStatus}
        </div>
        <nav
          aria-label={t('a11y.campaignNotes.pageTree')}
          data-testid="wiki-page-tree"
          style={{
            flex: fillHeight ? '1 1 auto' : undefined,
            minHeight: 0,
            overflowY: fillHeight ? 'auto' : undefined,
            // Room for the row hover controls so they aren't clipped by the
            // scroll container's edge.
            paddingRight: fillHeight ? 2 : undefined,
          }}
        >
          {pages.length === 0 ? (
            <div style={{ fontSize: 13, color: 'var(--text-muted)', padding: '8px 4px' }}>
              {t('wiki.noPages')}
            </div>
          ) : (
            <ul
              role="list"
              // Dropping in the empty space below the tree moves a page to the root.
              onDragOver={isOwner ? (e) => e.preventDefault() : undefined}
              onDrop={isOwner ? () => void onDropOnRoot() : undefined}
              style={{
                ...treeList,
                // Fill the scroll area so the drop-to-root zone covers the empty
                // space under a short tree, as it did in the page-flow layout.
                minHeight: fillHeight ? '100%' : 40,
              }}
            >
              {searching
                ? matches.map((p) => renderRow(p, 0, true))
                : roots.map((p) => renderRow(p, 0))}
            </ul>
          )}
        </nav>

        {/* Export is open to every member — a player can take their own copy of
            the campaign with them, including from an archived one. Import writes,
            so it stays owner-only and disappears once the campaign is archived.
            All three are real buttons (issue #289): the dashed style these used
            to wear read as an empty drop target rather than an action, and the
            export formats now live behind the one Export button. */}
        <div
          style={{
            marginTop: 12,
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
            flexShrink: 0,
          }}
        >
          <div style={{ display: 'flex', gap: 8 }}>
            <WikiExportMenu
              onExport={(f) => void exportWiki(f)}
              style={{ ...sidebarBtn, flex: 1 }}
            />
            {canImport && (
              // Import brings in whole pages, which has nothing to say to a
              // selection, so it greys out while one is active — the sidebar's
              // write action during multiselect is the delete below.
              <button
                onClick={() => setImporting(true)}
                disabled={multiSelecting}
                title={t('wiki.importTitle')}
                style={{
                  ...sidebarBtn,
                  flex: 1,
                  opacity: multiSelecting ? 0.45 : 1,
                  cursor: multiSelecting ? 'not-allowed' : 'pointer',
                }}
              >
                <LuUpload size={13} /> {t('wiki.import')}
              </button>
            )}
          </div>
          {/* Templates creates a page from an installed community note
              template, so it carries the same write gating as Import. */}
          {canImport && (
            <button
              onClick={() => setBrowsingTemplates(true)}
              title={t('wiki.templatesTitle')}
              style={sidebarBtn}
            >
              <LuLayoutTemplate size={13} /> {t('wiki.templates')}
            </button>
          )}
          {/* Bulk action on the selection. Animates in below Templates rather
              than appearing instantly, so a destructive button never lands under
              a cursor that was aiming at something else. */}
          {multiSelecting && (
            <button
              onClick={() => setBulkOpen(true)}
              style={{
                ...sidebarBtn,
                borderColor: 'var(--danger)',
                color: 'var(--danger)',
                // Reuses the app's shared fade-up keyframe.
                animation: 'fadeIn 180ms ease-out',
              }}
            >
              <LuTrash2 size={13} /> {t('wiki.deleteSelected')}
            </button>
          )}
        </div>
      </div>

      {/* Drag handle between the panes. Desktop only — on mobile the panes swap
          full-screen, so there's no divider to grab. The hit area is wider than
          the visible line so it's easy to catch with the mouse. */}
      {!isMobile && showList && showMain && (
        <div
          {...resizeHandleProps}
          aria-label={t('wiki.resizeSidebar')}
          title={t('wiki.resizeSidebar')}
          style={{
            flex: '0 0 auto',
            alignSelf: 'stretch',
            width: 9,
            margin: '0 5px',
            cursor: 'col-resize',
            background: 'transparent',
            border: 'none',
            padding: 0,
            display: 'flex',
            justifyContent: 'center',
            touchAction: 'none',
          }}
        >
          {/* The line itself: a hairline at rest, brightening while dragged or
              hovered so the divider reads as grabbable. */}
          <div
            style={{
              width: resizing ? 2 : 1,
              height: '100%',
              borderRadius: 1,
              background: resizing ? 'var(--gold)' : 'var(--border)',
              transition: 'background 120ms ease',
            }}
          />
        </div>
      )}

      {/* Main pane. Scrolls inside itself when the row is viewport-sized, so a
          long note stays clear of the page tree next to it. */}
      <div
        style={{
          flex: 1,
          minWidth: 0,
          display: showMain ? 'block' : 'none',
          height: fillHeight ? '100%' : undefined,
          minHeight: 0,
          overflowY: fillHeight ? 'auto' : undefined,
        }}
      >
        {/* In the note-reading view the "Pages" button shares the title's action
            row (below); here it only fronts the create/edit editors. */}
        {isMobile && (creating || editing) && (
          <button onClick={backToList} style={mobileBackBtn}>
            <LuArrowLeft size={14} /> {t('wiki.backToPages')}
          </button>
        )}
        {creating ? (
          <RecoverablePageEditor
            // Remount on each applied draft so the fields re-seed from it.
            key={draftToken}
            campaign={campaign}
            isOwner={isOwner}
            // A draft has no `id`, so PageEditor still treats it as a new page
            // and creates it on save — it just starts pre-filled.
            page={draft}
            allPages={pages}
            defaultParentId={createParentId}
            defaultPageType={createPageType}
            onSaved={handleSaved}
            onStored={handleStored}
            onCancel={(deletedId) => {
              setCreating(false)
              setDraft(null)
              if (!deletedId) return
              setSelectedId(null)
              setPage(null)
              loadList()
            }}
            leaveGuard={leaveGuard}
          />
        ) : !page ? (
          <div style={{ color: 'var(--text-muted)', fontSize: 14, padding: 20 }}>
            {t('wiki.selectPrompt')}
          </div>
        ) : editing ? (
          <RecoverablePageEditor
            campaign={campaign}
            isOwner={isOwner}
            page={page}
            allPages={pages}
            onSaved={handleSaved}
            onStored={handleStored}
            onCancel={() => setEditing(false)}
            leaveGuard={leaveGuard}
          />
        ) : (
          <div>
            {(() => {
              const audioIds = extractAudioEmbedIds(page.body)
              // Edit lives down in the metadata row beside the visibility
              // control, so this group is the "get this page out of my way"
              // pair: hide, then delete. They sit together because they answer
              // the same question and differ only in scope — hiding affects
              // only you and is offered on every page, while deleting is
              // author-only and permanent. Hide comes first so the reversible,
              // always-available action is the one nearest the cursor.
              //
              // In a personal campaign hide is gone and the group can be empty
              // again, so it renders only when it holds something.
              const hasActions = isSharedCampaign || page.can_delete || audioIds.length > 0
              const actionButtons = hasActions && (
                <div style={{ display: 'flex', gap: 8, flexShrink: 0 }}>
                  {audioIds.length > 0 && (
                    <button
                      onClick={() => playQueue(audioIds.map((id) => ({ id })))}
                      style={ghostBtn}
                      title={t('audio.playAll')}
                    >
                      <LuListMusic size={13} /> {t('audio.playAll')}
                    </button>
                  )}
                  {/* Hiding is per-user, so it is offered on every page — but
                      only where there are other people's notes to hide. */}
                  {isSharedCampaign && (
                    <button
                      onClick={() => void toggleHidden(page)}
                      title={t(page.is_hidden ? 'wiki.unhideTitle' : 'wiki.hideTitle')}
                      style={ghostBtn}
                    >
                      {page.is_hidden ? <LuEye size={13} /> : <LuEyeOff size={13} />}{' '}
                      {t(page.is_hidden ? 'wiki.unhide' : 'wiki.hide')}
                    </button>
                  )}
                  {page.can_delete && (
                    <button
                      onClick={() => void handleDelete()}
                      aria-label={`${t('common.delete')}: ${page.title}`}
                      title={t('common.delete')}
                      style={{ ...ghostBtn, color: 'var(--danger)' }}
                    >
                      <LuTrash2 size={13} />
                    </button>
                  )}
                </div>
              )
              const titleBlock = (
                <div>
                  <div
                    style={{ display: 'flex', alignItems: 'center', gap: 10, margin: '0 0 6px' }}
                  >
                    {page.can_edit ? (
                      <IconPicker
                        value={page.icon}
                        onChange={(icon) => changeIcon(page.id, icon)}
                        color={page.icon_color}
                        onColorChange={(c) => changeIconColor(page.id, c)}
                        fallback={
                          page.page_type === 'map' ? (
                            <LuMap size={20} aria-hidden="true" />
                          ) : (
                            <LuFileText size={20} aria-hidden="true" />
                          )
                        }
                        ariaLabel={t('wiki.iconLabel')}
                        compact
                        size={20}
                      />
                    ) : (
                      <CampaignIcon
                        name={page.icon}
                        fallback={page.page_type === 'map' ? LuMap : LuFileText}
                        size={20}
                        style={{ color: resolveIconColor(page.icon_color) }}
                      />
                    )}
                    <h2 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>{page.title}</h2>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    {/* Edit sits to the left of the permission control, so the
                        two controls that act on this page are adjacent. */}
                    {page.can_edit && (
                      <button onClick={() => setEditing(true)} style={ghostBtn}>
                        <LuPencil size={13} /> {t('common.edit')}
                      </button>
                    )}
                    {/* Only the author may reclassify; everyone else sees the
                        level as a plain badge. Neither appears in a personal
                        campaign, which has no audience to classify against. */}
                    {isSharedCampaign &&
                      (page.is_mine ? (
                        <VisibilityEditor
                          campaign={campaign}
                          isOwner={isOwner}
                          page={page}
                          onSetVisibility={changeVisibility}
                          onSetShares={(read, write) => void changeShares(read, write)}
                        />
                      ) : (
                        <VisibilityBadge visibility={page.visibility} authorIsGm={!isOwner} />
                      ))}
                    {page.created_by_name && (
                      <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                        {t('wiki.byAuthor', { name: page.created_by_name })}
                      </span>
                    )}
                  </div>
                </div>
              )

              // Mobile: a single toolbar row (← Pages | actions) above the title,
              // so the title gets the full width on the line below.
              if (isMobile) {
                return (
                  <>
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 8,
                        marginBottom: 12,
                      }}
                    >
                      <button onClick={backToList} style={mobileBackBtn}>
                        <LuArrowLeft size={14} /> {t('wiki.backToPages')}
                      </button>
                      {actionButtons}
                    </div>
                    <div style={{ marginBottom: 12 }}>{titleBlock}</div>
                  </>
                )
              }

              // Desktop: title block on the left, actions on the right.
              return (
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    justifyContent: 'space-between',
                    gap: 12,
                    marginBottom: 12,
                  }}
                >
                  {titleBlock}
                  {actionButtons}
                </div>
              )
            })()}

            {page.can_edit && hasDraft(draftKey(userId, campaign.id, page.id)) && (
              <DraftNotice message={t('wiki.draft.thisPage')} onReview={() => setEditing(true)} />
            )}

            {page.page_type === 'map' && (
              <WikiMapView
                campaignId={campaign.id}
                page={page}
                pages={pages}
                isGm={isOwner}
                noteHref={noteHref}
                onPageChanged={() => {
                  campaigns.getWikiPage(campaign.id, page.id).then(setPage).catch(reportError)
                }}
                onPagesChanged={() => loadList(page.id)}
              />
            )}

            {/* A map page's text is its description, and may be empty. */}
            {(page.page_type !== 'map' || !!page.body?.trim()) && (
              <div
                style={{
                  background: 'var(--bg-card)',
                  border: '1px solid var(--border)',
                  borderRadius: 12,
                  padding: '20px 24px',
                }}
              >
                <WikiMarkdown
                  // Below the campaign's h1 and this note's h2.
                  headingLevelOffset={2}
                  body={page.body}
                  campaignId={campaign.id}
                  pages={pages}
                  currentPageId={page.id}
                  onOpenPage={openPage}
                />
              </div>
            )}

            {page.backlinks?.length > 0 && (
              <div style={{ marginTop: 16 }}>
                <h3
                  style={{
                    fontSize: 12,
                    fontFamily: 'inherit',
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                    color: 'var(--text-muted)',
                    fontWeight: 600,
                    margin: '0 0 8px',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                  }}
                >
                  <LuArrowLeft size={13} /> {t('wiki.backlinks')}
                </h3>
                <ul
                  role="list"
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: 8,
                    listStyle: 'none',
                    margin: 0,
                    padding: 0,
                  }}
                >
                  {page.backlinks.map((b) => (
                    <li key={b.id}>
                      <Link
                        to={noteHref(b.id)}
                        replace
                        // A pin on this map page is (one of) its links here.
                        aria-label={
                          b.via_pin ? t('wikiMap.pinnedOn', { title: b.title }) : undefined
                        }
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 5,
                          padding: '5px 10px',
                          background: 'var(--bg-deep)',
                          border: '1px solid var(--border)',
                          borderRadius: 16,
                          color: 'var(--text-dim)',
                          cursor: 'pointer',
                          fontSize: 12,
                          textDecoration: 'none',
                        }}
                      >
                        {b.via_pin && <LuMapPin size={12} aria-hidden="true" />}
                        {b.via_pin ? t('wikiMap.pinnedOn', { title: b.title }) : b.title}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>

      {bulkOpen && (
        <WikiBulkActionDialog
          deleteCount={toDelete.length}
          hideCount={toHide.length}
          hiddenChildCount={hiddenChildCount}
          busy={bulkBusy}
          error={bulkError}
          onConfirm={() => void runBulkAction()}
          onCancel={closeBulk}
        />
      )}

      {importing && (
        <WikiImportModal
          campaignId={campaign.id}
          onClose={() => setImporting(false)}
          onImported={() => loadList()}
        />
      )}

      {browsingTemplates && (
        <WikiTemplateModal
          campaignId={campaign.id}
          onClose={() => setBrowsingTemplates(false)}
          onUsed={(draft: Partial<WikiPageDetail>) => {
            // Open the template's content as an *unsaved* page. Nothing is
            // written until the GM hits save, so picking the wrong template
            // costs a cancel rather than a delete.
            if (!mayLeave()) return
            setBrowsingTemplates(false)
            setEditing(false)
            setPage(null)
            setSelectedId(null)
            setDraft(draft)
            setDraftToken((n) => n + 1)
            setCreating(true)
          }}
        />
      )}
    </div>
  )
}

// The standard button the rest of the app uses (ghostBtn), widened to fill the
// sidebar column. Replaces the dashed placeholder style these controls carried,
// which read as an empty drop target rather than an action (issue #289).
const sidebarBtn: CSSProperties = {
  ...ghostBtn,
  display: 'flex',
  width: '100%',
  justifyContent: 'center',
  padding: '6px 10px',
  fontSize: 12,
}

// A filter toggle under the search box. Reads as pressed (gold) when active,
// matching the toolbar toggles elsewhere in the app.
const filterChip = (active: boolean): CSSProperties => ({
  display: 'inline-flex',
  alignItems: 'center',
  gap: 5,
  flex: 1,
  justifyContent: 'center',
  padding: '5px 8px',
  background: active ? 'var(--bg-card)' : 'var(--bg-deep)',
  border: `1px solid ${active ? 'var(--gold)' : 'var(--border)'}`,
  borderRadius: 8,
  color: active ? 'var(--gold)' : 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 12,
})

const mobileBackBtn: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 5,
  flexShrink: 0,
  padding: '7px 12px',
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  color: 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 13,
}

// The page tree's lists: plain stacks of rows, with no bullets or indent of
// their own (each row indents itself by depth).
const treeList: CSSProperties = {
  listStyle: 'none',
  margin: 0,
  padding: 0,
  display: 'flex',
  flexDirection: 'column',
  gap: 2,
}
