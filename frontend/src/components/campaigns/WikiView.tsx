import { useState, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft } from 'react-icons/lu'
import { campaigns, type Schema } from '../../api'
import { useAudioPlayer } from '../../context/AudioPlayerContext'
import { useAuth } from '../../context/AuthContext'
import useIsMobile from '../../hooks/useIsMobile'
import useKeepAwake from '../../hooks/useKeepAwake'
import useCollapsedSet from '../../hooks/useCollapsedSet'
import useLiveUpdates from '../../hooks/useLiveUpdates'
import { isOwnChange } from '../../lib/liveEvents'
import PageLoader from '../PageLoader'
import LoadError from '../LoadError'
import WikiImportModal from './WikiImportModal'
import WikiTemplateModal from './WikiTemplateModal'
import RecoverablePageEditor from './RecoverablePageEditor'
import WikiBulkActionDialog from './WikiBulkActionDialog'
import useFillViewport from './useFillViewport'
import useResizableWidth from './useResizableWidth'
import { defaultCollapsedParents } from './wikiShared'
import useWikiNoteParam from './wiki/useWikiNoteParam'
import useWikiPageList from './wiki/useWikiPageList'
import useWikiTreeReorder from './wiki/useWikiTreeReorder'
import useWikiOpenPage from './wiki/useWikiOpenPage'
import useWikiEditor from './wiki/useWikiEditor'
import useWikiBulkSelection from './wiki/useWikiBulkSelection'
import useWikiPageActions from './wiki/useWikiPageActions'
import WikiSidebarHeader from './wiki/WikiSidebarHeader'
import WikiPageTree from './wiki/WikiPageTree'
import WikiSidebarFooter from './wiki/WikiSidebarFooter'
import WikiPageHeader from './wiki/WikiPageHeader'
import WikiPageContent from './wiki/WikiPageContent'
import WikiHistoryModal from './wiki/WikiHistoryModal'
import WikiTrashModal from './wiki/WikiTrashModal'
import { mobileBackBtn } from './wiki/wikiViewStyles'

type Campaign = Schema<'CampaignOut'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>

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
  // The open note lives in the URL (`?note=<id>`) so a note is linkable.
  const { selectedId, setSelectedId, noteHref } = useWikiNoteParam(campaign.id)
  const {
    pages,
    setPages,
    listFailed,
    onlyMine,
    setOnlyMine,
    showHidden,
    setShowHidden,
    filtersRef,
    loadList,
    refreshList,
  } = useWikiPageList(campaign.id, isMobile, setSelectedId)
  const [query, setQuery] = useState('')
  const [importing, setImporting] = useState(false)
  // The open page's history, and the wiki's trash (issues #1090, #1091).
  const [historyOpen, setHistoryOpen] = useState(false)
  const [trashOpen, setTrashOpen] = useState(false)
  // Ids of parent pages whose children are collapsed in the sidebar tree,
  // persisted per campaign (per browser) so the choice survives navigation.
  // Until the user toggles one, a long wiki starts with every parent collapsed
  // except the open note's ancestors, so the note stays visible in the tree.
  const [collapsed, setCollapsed] = useCollapsedSet(
    `grimoire_wiki_collapsed_${campaign.id}`,
    defaultCollapsedParents(pages, selectedId),
    { storage: 'local' }
  )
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
  // Id of the tree row under the cursor — drives the hover-only row controls
  // (add-subpage, and the visibility glyph on fully-visible pages).
  const [hoveredRow, setHoveredRow] = useState<string | null>(null)
  const reorder = useWikiTreeReorder(campaign.id, pages, loadList, t)
  const { page, setPage, editing, setEditing, openPage, newer, refreshPage } = useWikiOpenPage(
    campaign.id,
    selectedId,
    setSelectedId,
    loadList
  )
  const editor = useWikiEditor({
    campaignId: campaign.id,
    setPage,
    setEditing,
    setSelectedId,
    setPages,
    filtersRef,
    loadList,
  })
  const { creating } = editor
  // Somebody else wrote, shared or deleted a note: follow it in the tree, and in
  // the open page unless it is being edited here.
  useLiveUpdates(
    (event) =>
      (event.type === 'note.updated' || event.type === 'note.deleted') &&
      event.campaign_id === campaign.id &&
      !isOwnChange(event),
    () => Promise.all([refreshPage(creating || editing), refreshList()])
  )
  // Notes open at the table stay on screen (issue #1092); the page list alone
  // is a place to pick one from.
  useKeepAwake(creating || editing || !!page)

  // Tell the parent when the note pane is shown full-screen on mobile, so it can
  // hide its own header (campaign title / back-to-overview) and give the note the
  // whole screen. Only meaningful on mobile; desktop shows both panes.
  const viewingNoteOnMobile = isMobile && (creating || editing || !!page)
  useEffect(() => {
    onViewingNoteChange?.(viewingNoteOnMobile)
  }, [viewingNoteOnMobile, onViewingNoteChange])

  const bulk = useWikiBulkSelection({
    campaignId: campaign.id,
    pages,
    selectedId,
    setSelectedId,
    setPage,
    loadList,
    t,
  })
  const actions = useWikiPageActions({
    campaignId: campaign.id,
    page,
    setPage,
    selectedId,
    setSelectedId,
    showHidden,
    loadList,
    t,
  })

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

  // A restored version changes the open page's title and text, so it is read
  // again, and the list with it (the title shows there too).
  const reloadOpenPage = async () => {
    if (!page) return
    const id = page.id
    try {
      setPage(await campaigns.getWikiPage(campaign.id, id))
    } catch {
      setPage(null)
    }
    loadList(id)
  }

  const toggleCollapse = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  if (pages === null)
    return listFailed ? <LoadError onRetry={() => loadList()} /> : <PageLoader variant="d20" />

  // On phones the tree and note can't share a row (the note ends up ~50px wide),
  // so we swap between them full-screen: show the tree until a page is opened
  // (or a create/edit starts), then show only the note with a "Pages" button
  // back to the list. On desktop both panes render side by side as before.
  const showMainOnMobile = creating || editing || !!page
  const showList = !isMobile || !showMainOnMobile
  const showMain = !isMobile || showMainOnMobile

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
        <WikiSidebarHeader
          campaignId={campaign.id}
          userId={userId}
          creating={creating}
          canCreate={!campaign.locked}
          startCreate={editor.startCreate}
          query={query}
          setQuery={setQuery}
          isSharedCampaign={isSharedCampaign}
          onlyMine={onlyMine}
          setOnlyMine={setOnlyMine}
          showHidden={showHidden}
          setShowHidden={setShowHidden}
          multiSelecting={bulk.multiSelecting}
          selectedCount={bulk.selectedIds.size}
          clearSelection={bulk.clearSelection}
        />
        <WikiPageTree
          pages={pages}
          query={query}
          fillHeight={fillHeight}
          isOwner={isOwner}
          treeStatus={reorder.treeStatus}
          onDropOnRoot={reorder.onDropOnRoot}
          rows={{
            t,
            campaign,
            isSharedCampaign,
            selectedId,
            creating,
            collapsed,
            toggleCollapse,
            multiSelecting: bulk.multiSelecting,
            selectedIds: bulk.selectedIds,
            dropTarget: reorder.dropTarget,
            setDropTarget: reorder.setDropTarget,
            hoveredRow,
            setHoveredRow,
            noteHref,
            onPageDragStart: reorder.onPageDragStart,
            onPageDragOver: reorder.onPageDragOver,
            onDropOnPage: reorder.onDropOnPage,
            moveWithKeyboard: reorder.moveWithKeyboard,
            changeIcon: actions.changeIcon,
            changeIconColor: actions.changeIconColor,
            changePageVisibility: actions.changePageVisibility,
            toggleHidden: actions.toggleHidden,
            toggleSelected: bulk.toggleSelected,
            clearSelection: bulk.clearSelection,
            mayLeave: editor.mayLeave,
            setCreating: editor.setCreating,
            startCreate: editor.startCreate,
          }}
        />
        <WikiSidebarFooter
          campaignId={campaign.id}
          canImport={canImport}
          multiSelecting={bulk.multiSelecting}
          onImport={() => setImporting(true)}
          onBrowseTemplates={() => editor.setBrowsingTemplates(true)}
          onOpenTrash={() => setTrashOpen(true)}
          onBulkAction={() => bulk.setBulkOpen(true)}
        />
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
          <button onClick={editor.backToList} style={mobileBackBtn}>
            <LuArrowLeft size={14} /> {t('wiki.backToPages')}
          </button>
        )}
        {creating ? (
          <RecoverablePageEditor
            // Remount on each applied draft so the fields re-seed from it.
            key={editor.draftToken}
            campaign={campaign}
            isOwner={isOwner}
            // A draft has no `id`, so PageEditor still treats it as a new page
            // and creates it on save — it just starts pre-filled.
            page={editor.draft}
            allPages={pages}
            newer={newer}
            defaultParentId={editor.createParentId}
            defaultPageType={editor.createPageType}
            onSaved={editor.handleSaved}
            onStored={editor.handleStored}
            onCancel={editor.cancelCreate}
            leaveGuard={editor.leaveGuard}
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
            newer={newer}
            onSaved={editor.handleSaved}
            onStored={editor.handleStored}
            onCancel={() => setEditing(false)}
            leaveGuard={editor.leaveGuard}
          />
        ) : (
          <div>
            <WikiPageHeader
              campaign={campaign}
              isMobile={isMobile}
              isSharedCampaign={isSharedCampaign}
              page={page}
              playQueue={playQueue}
              onBack={editor.backToList}
              onEdit={() => setEditing(true)}
              onHistory={() => setHistoryOpen(true)}
              toggleHidden={actions.toggleHidden}
              handleDelete={actions.handleDelete}
              changeIcon={actions.changeIcon}
              changeIconColor={actions.changeIconColor}
              changeVisibility={actions.changeVisibility}
              changeShares={actions.changeShares}
            />
            <WikiPageContent
              campaignId={campaign.id}
              isOwner={isOwner}
              isGroup={!!campaign.is_gm_campaign}
              userId={userId}
              page={page}
              setPage={setPage}
              pages={pages}
              noteHref={noteHref}
              loadList={loadList}
              openPage={openPage}
              onEdit={() => setEditing(true)}
            />
          </div>
        )}
      </div>

      {bulk.bulkOpen && (
        <WikiBulkActionDialog
          deleteCount={bulk.toDelete.length}
          hideCount={bulk.toHide.length}
          hiddenChildCount={bulk.hiddenChildCount}
          busy={bulk.bulkBusy}
          error={bulk.bulkError}
          onConfirm={() => void bulk.runBulkAction()}
          onCancel={bulk.closeBulk}
        />
      )}

      {importing && (
        <WikiImportModal
          campaignId={campaign.id}
          onClose={() => setImporting(false)}
          onImported={() => loadList()}
        />
      )}

      {historyOpen && page && (
        <WikiHistoryModal
          campaignId={campaign.id}
          page={page}
          onRestored={() => void reloadOpenPage()}
          onClose={() => setHistoryOpen(false)}
        />
      )}

      {trashOpen && (
        <WikiTrashModal
          campaignId={campaign.id}
          canWrite={!campaign.locked}
          // Back in the list, and opened.
          onRestored={(id) => loadList(id)}
          onClose={() => setTrashOpen(false)}
        />
      )}

      {editor.browsingTemplates && (
        <WikiTemplateModal
          campaignId={campaign.id}
          onClose={() => editor.setBrowsingTemplates(false)}
          onUsed={(draft: Partial<WikiPageDetail>) => editor.applyTemplate(draft)}
        />
      )}
    </div>
  )
}
