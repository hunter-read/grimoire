import { useState, useCallback } from 'react'
import {
  Link,
  Navigate,
  useParams,
  useNavigate,
  useLocation,
  useSearchParams,
} from 'react-router-dom'
import useSessionState from '../hooks/useSessionState'
import useSystemSearch from '../hooks/useSystemSearch'
import useRestoredView from '../hooks/useRestoredView'
import usePageTitle from '../hooks/usePageTitle'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft } from 'react-icons/lu'
import { type Schema } from '../api'
import SystemCompendium from '../components/compendium/SystemCompendium'
import { compendiumPath } from '../components/compendium/compendiumPaths'

import { useAuth } from '../context/AuthContext'
import PageLoader from '../components/PageLoader'
import { spinnerForPath } from '../components/spinnerVariants'
import Spinner from '../components/Spinner'
import LoadError from '../components/LoadError'
import SystemEditor from '../components/system/SystemEditor'
import SystemContainerView from '../components/system/SystemContainerView'
import CategoryGroupToggle from '../components/system/CategoryGroupToggle'
import SystemHeaderInfo from '../components/system/SystemHeaderInfo'
import SystemHeaderActions from '../components/system/SystemHeaderActions'
import SystemShelf from '../components/system/SystemShelf'
import SystemShelfOverlays from '../components/system/SystemShelfOverlays'
import {
  DEFAULT_BOOK_FILTER,
  nodeBooks,
  orderedCategoryKeys,
  type BookFilter,
  type SetState,
} from '../components/system/systemDetailHelpers'
import useShelf from '../hooks/useShelf'
import useShelfCollapse from '../hooks/useShelfCollapse'
import useSystemBulkActions from '../hooks/useSystemBulkActions'
import useSystemDetailData from '../hooks/useSystemDetailData'
import { getFolderPlacement } from '../hooks/useUserPrefs'
import CollapseExpandButtons from '../components/CollapseExpandButtons'
import usePins from '../hooks/usePins'
import useViewMode from '../hooks/useViewMode'
import type { SortFilterState } from '../components/library/SortFilterBar'
import type { ShelfDownload } from '../components/system/BookFolderGroup'
import { systemDisplayName } from '../utils/systemDisplayName'
import useTagLabels from '../hooks/useTagLabels'
import { gameTypeForPath, libraryBase, systemPath } from '../utils/armory'

type System = Schema<'SystemDetail'>
type Book = Schema<'BookOut'>

export default function SystemDetailView() {
  const { t } = useTranslation()
  const { systemId, contentType, entryId } = useParams()
  const navigate = useNavigate()
  // The Compendium tab (issue #835) shares the system's route, one level down.
  const { pathname, search, hash } = useLocation()
  const onCompendium = /\/compendium(\/|$)/.test(pathname)
  const [searchParams] = useSearchParams()
  const user = useAuth()?.user
  const isEditor = user?.role === 'admin' || user?.role === 'gm'
  const pins = usePins('systems')
  // Returning from the reader restores the search/sort/filter you left behind;
  // navigating here fresh always starts clean.
  const restoreView = useRestoredView()
  const [editing, setEditing] = useState(false)
  const [editingBookId, setEditingBookId] = useState<string | null>(null)
  // Whether books are split into category sections (default) or shown as one
  // flat sorted list. Persisted per system for the session. Sort/filter state
  // is independent of this toggle.
  const [grouped, setGrouped] = useSessionState(`grimoire:system:${systemId}:grouped`, true) as [
    boolean,
    SetState<boolean>,
  ]
  // Books sort/filter now flow through the shared SortFilterBar state, with
  // server-backed saved presets (scope "books"). Favourites/tags/explicit/genre
  // all live in filters; the category grouping below is preserved.
  // Persisted only for a return trip from the reader (issue: a search/filter set
  // before opening a book should still be there on back, but a fresh visit to the
  // system starts from the user's default preset).
  const [bookFilter, setBookFilter] = useSessionState(
    `grimoire:system:${systemId}:book-filter`,
    DEFAULT_BOOK_FILTER,
    { restore: restoreView }
  ) as [BookFilter, SetState<BookFilter>]
  const [defaultApplied, setDefaultApplied] = useState(restoreView)

  // The summary, filter options, category/subfolder tree and the books
  // themselves all come from the server, the books a page at a time
  // (issue #221) - a system can hold tens of thousands of them.
  const shelfData = useShelf(systemId, {
    grouped,
    bookFilter,
    ready: defaultApplied,
  })
  const { system, setSystem, facets, shelf, pages } = shelfData

  // Which categories and subfolders are collapsed, and collapse/expand all.
  const collapse = useShelfCollapse(systemId, shelf)
  const { collapsedCats, collapsedSubfolders, allCollapsed, collapseAll, expandAll } = collapse
  // Two independent view modes: the book list below uses the "book" preference,
  // while a container system's child-system grid uses the "system" one — the same
  // setting the main library grid uses (issue #296). Sharing one mode made
  // changing the system layout silently restyle every book list.
  const [viewMode, cycleViewMode] = useViewMode('book')
  const [systemViewMode, cycleSystemViewMode] = useViewMode('system')
  const systemSearch = useSystemSearch(systemId, restoreView)
  const { searchResults, searching } = systemSearch
  const [downloadModal, setDownloadModal] = useState<ShelfDownload | null>(null)

  // Bulk multiselect (books only), its actions, and applying book edits.
  const bulkActions = useSystemBulkActions(shelfData)
  const { bulk, bulkMode, selectedBookIds, applyBookEdits } = bulkActions
  // Shared-tag display labels for book tags (filter values match on internal key).
  const bookTagLabels = useTagLabels('book') as Record<string, string>

  // The compendium's links, book folder tags, search-matched books and the
  // saved books filter presets.
  const {
    compendium,
    setCompendium,
    bookFolderTags,
    editingFolderKey,
    setEditingFolderKey,
    saveBookFolderTags,
    matchedBooks,
    savedBookFilters,
    handleSaveBookPreset,
    setBookPresetDefault,
    removeBookPreset,
  } = useSystemDetailData({
    systemId,
    gameType: gameTypeForPath(pathname),
    searchResults,
    bookFilter,
    setBookFilter,
    defaultApplied,
    setDefaultApplied,
  })

  // A variant link changed. Reload, then follow the promotion: the newly
  // promoted copy is the row that exists now, so the editor re-opens on it
  // rather than on an id that has just become a hidden variant. It may sit in a
  // different category than the book it replaced, which is exactly why this
  // cannot be a local patch.
  const { reload } = shelfData
  const handleVariantsChanged = useCallback(
    (newMainId?: string | null) => {
      reload()
      if (newMainId) setEditingBookId(newMainId)
    },
    [reload]
  )

  // Named once loaded; RouteAnnouncer reads the title out after a navigation.
  usePageTitle(system ? systemDisplayName(system) : null)

  if (shelfData.systemError)
    return <LoadError notFound={shelfData.systemError.notFound} onRetry={reload} />

  if (!system) return <PageLoader variant={spinnerForPath(pathname)} />

  // A link that knew only the system's id (a favourite, a campaign, a gallery
  // item's shelf) opens it under /library. A wargame belongs under /armory, and
  // the section decides which saved filters and default the shelf uses, so move
  // it there; SystemDetailRoute then starts the view over in that section.
  const home = libraryBase(system.game_type)
  const section = /^\/(library|armory)(?=\/|$)/.exec(pathname)?.[0]
  if (section && section !== home)
    return (
      <Navigate replace to={{ pathname: home + pathname.slice(section.length), search, hash }} />
    )

  // A system nested in a container (issues #261, #262) was reached *through* that
  // container, so going "back" returns there rather than skipping to the library
  // root. The same holds for a container nested in another container (issue #498).
  // Container names may be raw folder slugs, hence the prettified label.
  const backTarget = system.parent_id
    ? {
        to: `${libraryBase(system.game_type)}/system/${system.parent_id}`,
        label: t('systemDetail.backTo', {
          name: systemDisplayName({
            name: system.parent_name || '',
            is_one_page: system.parent_is_one_page,
          }),
        }),
      }
    : system.game_type === 'wargame'
      ? { to: '/armory', label: t('systemDetail.backToArmory') }
      : { to: '/library', label: t('systemDetail.backToLibrary') }

  // Special collections (system-agnostic + one-page/small RPGs) are not real
  // game systems, so they don't expose editable system metadata.
  const isSpecialCollection = system.is_system_agnostic || system.is_one_page
  const canEditSystemMeta = isEditor && !isSpecialCollection
  // The tab appears once something is linked; an editor links it from Edit.
  const hasCompendium = Boolean(
    compendium &&
    (compendium.packs?.length || compendium.sheets?.length || compendium.content_types?.length)
  )
  const compendiumRef = { systemId: system.id, gameType: system.game_type }

  // The bar hands back the state it was given, so its `filters` is still set.
  const updateBookFilter = (next: SortFilterState) => setBookFilter(next as BookFilter)

  // How folders are ordered against the books beside them: the active sort plus
  // the user's folder-placement preference (issue #448).
  const folderOrder = {
    sort: bookFilter.sort,
    order: bookFilter.order,
    placement: getFolderPlacement(),
  }

  // Category render order (built-ins first, then any custom categories).
  const orderedCatKeys = orderedCategoryKeys(shelf)

  // Loaded books in on-screen order, for shift-range selection (see nodeBooks).
  const orderedBookIds = grouped
    ? orderedCatKeys.flatMap((cat) => nodeBooks(shelf[cat], pages, folderOrder).map((b) => b.id))
    : shelfData.flatBooks.map((b) => b.id)
  const toggleBookSelect = (id: string, mods: { shift?: boolean; meta?: boolean } = {}) =>
    bulk.toggleItem(id, { ...mods, orderedIds: orderedBookIds })

  // Shared handlers passed down to the category sections.
  const saveBook = (bookId: string, updated: Partial<Book>) => applyBookEdits({ [bookId]: updated })

  // The books part of the page: the sort/filter bar, then the shelf grouped by
  // category or as one flat list. A container shows it under its systems too.
  const shelfBody = (
    <SystemShelf
      system={system}
      shelfData={shelfData}
      searchResults={searchResults}
      searching={searching}
      matchedBooks={matchedBooks}
      bookFilter={bookFilter}
      onBookFilterChange={updateBookFilter}
      bookTagLabels={bookTagLabels}
      savedBookFilters={savedBookFilters}
      onSavePreset={handleSaveBookPreset}
      onSetDefault={setBookPresetDefault}
      onDeletePreset={removeBookPreset}
      isEditor={isEditor}
      bulkMode={bulkMode}
      onToggleBulk={bulkMode ? bulk.exit : bulk.enter}
      selectedBookIds={selectedBookIds}
      onToggleBook={toggleBookSelect}
      viewMode={viewMode}
      onCycleViewMode={cycleViewMode}
      grouped={grouped}
      orderedCatKeys={orderedCatKeys}
      folderOrder={folderOrder}
      collapse={collapse}
      bookFolderTags={bookFolderTags}
      editingFolderKey={editingFolderKey}
      onEditFolder={setEditingFolderKey}
      onSaveBookFolderTags={saveBookFolderTags}
      editingBookId={editingBookId}
      setEditingBookId={setEditingBookId}
      onSaveBook={saveBook}
      onVariantsChanged={handleVariantsChanged}
      onDownload={setDownloadModal}
    />
  )
  // Overlays and dialogs the shelf opens; fixed-position, so placement is free.
  const shelfOverlays = (
    <SystemShelfOverlays
      downloadModal={downloadModal}
      onCloseDownload={() => setDownloadModal(null)}
      actions={bulkActions}
      existingCategories={facets.categories}
      systemGenres={system.genres || []}
    />
  )

  // Container folders hold systems, not categories (issues #261, #262), so they
  // render their children as a system grid instead of a book list. A container
  // with no children yet falls through to the normal view rather than showing an
  // empty grid — that way a half-scanned library still shows whatever it found.
  // The agnostic collection carries a container kind but is not a shelf of
  // systems — its subfolders are categories — so it falls through to the normal
  // book view below (issue: marking a folder .system-agnostic-container turned
  // its categories into systems and emptied the collection page).
  //
  // A container's own books - its shared-library/ folder, and books linked onto
  // it (issue #446) - are listed under the systems, in the book view mode.
  if (system.container_kind && !system.is_system_agnostic && (system.children || []).length > 0) {
    return (
      <SystemContainerView
        system={system}
        viewMode={systemViewMode}
        onCycleViewMode={cycleSystemViewMode}
        canEdit={isEditor}
        backLabel={backTarget.label}
        onBack={() => void navigate(backTarget.to, { state: { restoreView: true } })}
        onCoverChange={(cover: Partial<System>) => setSystem((s) => (s ? { ...s, ...cover } : s))}
        onChildrenChange={(update: (children: System['children']) => System['children']) =>
          setSystem((s) => (s ? { ...s, children: update(s.children) } : s))
        }
        booksSelecting={bulkMode}
        onSelectingChange={(selecting) => {
          if (selecting && bulkMode) bulk.exit()
        }}
        books={
          system.book_count > 0 ? (
            <>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: 12,
                  marginBottom: 12,
                }}
              >
                <h2 id="container-books-heading" style={{ fontSize: 22, margin: 0 }}>
                  {t('systemContainer.sharedBooks')}
                </h2>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <CategoryGroupToggle grouped={grouped} onToggle={setGrouped} />
                  <CollapseExpandButtons
                    onCollapseAll={collapseAll}
                    onExpandAll={expandAll}
                    collapseDisabled={!grouped || allCollapsed}
                    expandDisabled={!grouped || (!collapsedCats.size && !collapsedSubfolders.size)}
                  />
                </div>
              </div>
              {shelfBody}
              {shelfOverlays}
            </>
          ) : null
        }
      />
    )
  }

  return (
    <div
      className="fade-in"
      style={{ display: 'flex', flexDirection: 'column', minHeight: '100%' }}
    >
      <div
        style={{
          padding: 'clamp(20px, 4vw, 32px) clamp(16px, 4vw, 40px)',
          maxWidth: 1200,
          width: '100%',
          margin: '0 auto',
          boxSizing: 'border-box',
          flex: 1,
        }}
      >
        {/* Header */}
        <div style={{ marginBottom: 32 }}>
          {/* A link, since it goes somewhere: it is announced as one, and it
              opens in a new tab like any other. */}
          <Link
            to={backTarget.to}
            state={{ restoreView: true }}
            style={{
              color: 'var(--text-dim)',
              fontSize: 15,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
              marginBottom: 16,
            }}
          >
            <LuArrowLeft size={15} /> {backTarget.label}
          </Link>

          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              flexWrap: 'wrap',
              gap: 16,
            }}
          >
            <SystemHeaderInfo system={system} compendium={compendium} />

            <SystemHeaderActions
              system={system}
              onCompendium={onCompendium}
              search={systemSearch}
              pinned={pins.isPinned(system.id)}
              onTogglePin={() => void pins.toggle(system.id)}
              canEditSystemMeta={canEditSystemMeta}
              editing={editing}
              onToggleEditing={() => setEditing(!editing)}
              onDownload={setDownloadModal}
              isEditor={isEditor}
              grouped={grouped}
              onToggleGrouped={setGrouped}
              collapse={collapse}
            />
          </div>
        </div>

        {/* Edit Panel (system metadata) — never for special collections. */}
        {editing && canEditSystemMeta && (
          <SystemEditor
            system={system}
            onSave={(updated: Partial<System>) => {
              setSystem({ ...system, ...updated })
              setEditing(false)
            }}
            // Cover uploads apply immediately, so reflect them without closing
            // the editor or discarding unsaved metadata edits.
            onCoverChange={(cover: Partial<System>) =>
              setSystem((s) => (s ? { ...s, ...cover } : s))
            }
            // Linking or unlinking Grimoire Codex DB is saved at once, like a cover.
            onCodexLinkChange={(codexId: string | null) =>
              setSystem((s) => (s ? { ...s, codex_id: codexId } : s))
            }
            // So are its compendium links.
            onCompendiumChange={setCompendium}
            onDelete={() => void navigate(backTarget.to, { replace: true })}
          />
        )}

        {hasCompendium || onCompendium ? (
          <nav
            aria-label={t('compendium.systemSections')}
            style={{
              display: 'flex',
              gap: 4,
              borderBottom: '1px solid var(--border)',
              marginBottom: 24,
            }}
          >
            {[
              { to: systemPath(system), label: t('compendium.booksTab'), active: !onCompendium },
              {
                to: compendiumPath(compendiumRef),
                label: t('compendium.tab'),
                active: onCompendium,
              },
            ].map((tab) => (
              <Link
                key={tab.to}
                to={tab.to}
                aria-current={tab.active ? 'page' : undefined}
                style={{
                  padding: '8px 14px',
                  marginBottom: -1,
                  fontSize: 14,
                  textDecoration: 'none',
                  color: tab.active ? 'var(--text)' : 'var(--text-muted)',
                  fontWeight: tab.active ? 600 : 400,
                  borderBottom: `2px solid ${tab.active ? 'var(--gold)' : 'transparent'}`,
                }}
              >
                {tab.label}
              </Link>
            ))}
          </nav>
        ) : null}

        {!onCompendium ? (
          shelfBody
        ) : compendium ? (
          <SystemCompendium
            {...compendiumRef}
            summary={compendium}
            contentType={contentType}
            entryId={entryId}
            origin={searchParams.get('origin')}
          />
        ) : compendium === null ? (
          <p role="alert" style={{ color: 'var(--danger)' }}>
            {t('compendium.loadFailed')}
          </p>
        ) : (
          <Spinner />
        )}
      </div>

      {shelfOverlays}
    </div>
  )
}
