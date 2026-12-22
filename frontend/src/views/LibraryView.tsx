import { useState, useEffect, useMemo, useRef } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuLibrary, LuChevronDown, LuChevronRight } from 'react-icons/lu'
import api, { mediaUrl, type Schema } from '../api'
import PageLoader from '../components/PageLoader'
import LoadError from '../components/LoadError'
import useViewMode from '../hooks/useViewMode'
import { getUserPrefs, saveUserPref } from '../hooks/useUserPrefs'
import { getRecentBooks, getBookPrefs, removeRecentBook } from '../hooks/useBookPrefs'
import { useFavorites } from '../context/FavoritesContext'
import { useAuth } from '../context/AuthContext'
import useSystemLibrary from '../hooks/useSystemLibrary'
import usePageTitle from '../hooks/usePageTitle'
import useSavedFilters from '../hooks/useSavedFilters'
import useUrlSortFilterState from '../hooks/useUrlSortFilterState'
import useSlashToSearch from '../hooks/useSlashToSearch'
import usePins from '../hooks/usePins'
import SystemGrid from '../components/library/SystemGrid'
import { buildLibraryGrid } from '../components/library/libraryGrid'
import SystemGroupToggle from '../components/library/SystemGroupToggle'
import AgnosticChip from '../components/library/AgnosticChip'
import SystemSortFilterBar from '../components/library/SystemSortFilterBar'
import type { SortFilterState } from '../components/library/FilterModal'
import SearchInput from '../components/library/SearchInput'
import PinnedStrip from '../components/pins/PinnedStrip'
import { DEFAULT_SORT_FILTER } from '../hooks/useSortFilterState'
import { queryTags } from '../components/library/tagQuery'
import BulkActionBar from '../components/BulkActionBar'
import SystemBulkEdit from '../components/library/SystemBulkEdit'
import LazyImg from '../components/LazyImg'
import { libraryBase, savedFilterScope, type GameType } from '../utils/armory'

type SystemSummary = Schema<'SystemSummary'>

export interface LibraryViewProps {
  /**
   * Which shelves to show: the role-playing library (`books/`) or the Armory,
   * the wargame books in `armory/`. The two are the same view over a different
   * game type.
   */
  gameType?: GameType
}

// How much of each description the grid asks for: enough to fill the three
// lines a card shows at its widest.
const CARD_DESCRIPTION_CHARS = 400

export default function LibraryView({ gameType = 'ttrpg' }: LibraryViewProps) {
  const { t } = useTranslation()
  const isArmory = gameType === 'wargame'
  // Copy keys: the Armory has its own title, subtitle and search wording.
  const copy = isArmory ? 'armory' : 'library'
  const base = libraryBase(gameType)
  const { isFavorite } = useFavorites()
  const { user } = useAuth()!
  const canEdit = user?.role === 'admin' || user?.role === 'gm'
  const [systems, setSystems] = useState<SystemSummary[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [viewMode, cycleViewMode] = useViewMode('system')
  const [recentBooks, setRecentBooks] = useState(() => getRecentBooks())
  const [recentCollapsed, setRecentCollapsed] = useState(
    () => getUserPrefs().recentCollapsed === true
  )
  // Whether container folders show as single cards (default) or are flattened
  // into their child systems. A lasting browsing preference, so it persists
  // across reloads rather than only for the session.
  const [grouped, setGrouped] = useState(() => getUserPrefs().systemsGrouped !== false)
  const [showBulkEdit, setShowBulkEdit] = useState(false)
  const library = useSystemLibrary(systems, setSystems)
  const { bulk, allTags } = library
  // The Armory keeps presets and a default of its own (see savedFilterScope).
  const systemFilters = useSavedFilters(savedFilterScope('systems', gameType))
  // Session-persisted, so coming back from a system keeps the user's filters
  // instead of re-applying their saved default over them - and mirrored in the
  // address, so a filtered library can be bookmarked or shared.
  const [sortFilter, setSortFilter] = useUrlSortFilterState<SortFilterState>(
    isArmory ? 'grimoire:armory:sortFilter' : 'grimoire:systems:sortFilter',
    systemFilters,
    DEFAULT_SORT_FILTER
  )
  const searchRef = useRef<HTMLInputElement>(null)
  useSlashToSearch(searchRef)
  const pins = usePins('systems')

  // Worked out once per change to the list, the filters or the grouping, not
  // on every render: a selection click re-renders the page, and re-sorting a
  // few thousand systems for it was most of the cost.
  const grid = useMemo(
    () =>
      systems &&
      buildLibraryGrid(systems, {
        sortFilter,
        grouped,
        isFavorite: (id: string) => isFavorite('system', id),
      }),
    [systems, sortFilter, grouped, isFavorite]
  )

  usePageTitle(t(isArmory ? 'nav.armory' : 'nav.library'))

  // Children are fetched up front so the group toggle can flatten containers
  // without a second round trip; the grouped view filters them back out.
  // A card shows three lines of the description, and whole descriptions are
  // most of a large library's response, so only the start of each is asked for.
  useEffect(() => {
    let current = true
    setLoadFailed(false)
    api
      .get(
        `/systems?include_children=true&game_type=${gameType}&description_chars=${CARD_DESCRIPTION_CHARS}`
      )
      .then((list) => {
        if (current) setSystems(list)
      })
      .catch(() => {
        if (current) setLoadFailed(true)
      })
    return () => {
      current = false
    }
  }, [attempt, gameType])

  if (!systems && loadFailed) return <LoadError onRetry={() => setAttempt((n) => n + 1)} />

  if (!systems || !grid) return <PageLoader variant={gameType === 'wargame' ? 'swords' : 'spell'} />

  // Favorites and tags now live in the SortFilterBar filter section.
  const activeFilters = sortFilter.filters || {}
  // Tags currently filtering the grid (set via the Filters modal's Tags
  // dropdown). Presence sentinels aren't tags, so they stay out of this set.
  const selectedTags = new Set(queryTags(activeFilters.tags).map((tg) => tg.toLowerCase()))
  const favOnly = activeFilters.favorites === true
  const {
    gridSystems,
    normalSystems,
    selectableIds,
    hasContainers,
    specialSystems,
    hasNormalSystems,
    isEmptyLibrary,
  } = grid
  const tagFiltered = selectedTags.size > 0
  const sortKey = sortFilter.sort || 'name'

  return (
    <div
      className="fade-in"
      style={{ display: 'flex', flexDirection: 'column', minHeight: '100%' }}
    >
      <div
        style={{
          padding: 'clamp(20px, 4vw, 32px) clamp(16px, 4vw, 40px)',
          maxWidth: 1400,
          width: '100%',
          margin: '0 auto',
          boxSizing: 'border-box',
          flex: 1,
        }}
      >
        {/* The page's own heading. Each section below carries an h2 and none of
            them reads as the page title, so this one is for screen readers. */}
        <h1 className="sr-only">{t('nav.library')}</h1>

        <PinnedStrip
          label={t('pins.systemsLabel')}
          links={pins.pins.flatMap((pin) => {
            const system = systems.find((s) => s.id === pin.target)
            return system ? [{ pin, label: system.name, to: `${base}/system/${system.id}` }] : []
          })}
          onUnpin={(pin) => void pins.toggle(pin.target)}
        />

        {/* Recently Opened */}
        {!isArmory && recentBooks.length > 0 && (
          <section aria-labelledby="recently-opened-heading" style={{ marginBottom: 40 }}>
            {/* A heading wrapping the toggle, so the section is reachable by
                heading navigation and still collapses from the same control. */}
            <h2
              id="recently-opened-heading"
              style={{ margin: 0, font: 'inherit', color: 'inherit', letterSpacing: 'normal' }}
            >
              <button
                onClick={() => {
                  const next = !recentCollapsed
                  setRecentCollapsed(next)
                  saveUserPref('recentCollapsed', next)
                }}
                aria-expanded={!recentCollapsed}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  background: 'none',
                  border: 'none',
                  padding: 0,
                  marginBottom: recentCollapsed ? 0 : 12,
                  cursor: 'pointer',
                  fontSize: 16,
                  color: 'var(--text-dim)',
                  fontWeight: 500,
                  letterSpacing: '0.05em',
                  textTransform: 'uppercase',
                }}
              >
                {recentCollapsed ? <LuChevronRight size={16} /> : <LuChevronDown size={16} />}
                {t('library.recentlyOpened')}
              </button>
            </h2>
            <ul
              role="list"
              className="card-list"
              style={{
                display: recentCollapsed ? 'none' : 'flex',
                gap: 10,
                flexWrap: 'wrap',
              }}
            >
              {recentBooks.map((book) => {
                const lastPage = getBookPrefs(book.id).page || 1
                const progress =
                  (book.page_count ?? 0) > 0 ? Math.min(lastPage / book.page_count!, 1) : 0
                const total = (book.page_count ?? 0) > 0 ? book.page_count : '?'
                return (
                  // A real link rather than a click handler on a div, so it is
                  // reached with Tab and announced as a link. The remove button
                  // sits beside it, since a button cannot live inside a link.
                  <li key={book.id} style={{ position: 'relative', maxWidth: 260 }}>
                    <Link
                      to={`/library/book/${book.id}?page=${lastPage}`}
                      state={{ from: '/library' }}
                      onMouseEnter={(e) =>
                        (e.currentTarget.style.background = 'var(--bg-card-hover)')
                      }
                      onMouseLeave={(e) => (e.currentTarget.style.background = 'var(--bg-card)')}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 10,
                        height: '100%',
                        boxSizing: 'border-box',
                        background: 'var(--bg-card)',
                        border: '1px solid var(--border)',
                        borderRadius: 8,
                        padding: '8px 24px 8px 12px',
                        color: 'var(--text)',
                        textDecoration: 'none',
                        position: 'relative',
                        overflow: 'hidden',
                      }}
                    >
                      {progress > 0 && (
                        <div
                          aria-hidden="true"
                          style={{
                            position: 'absolute',
                            bottom: 0,
                            left: 0,
                            right: 0,
                            height: 2,
                            background: 'var(--bg-deep)',
                          }}
                        >
                          <div
                            style={{
                              width: `${progress * 100}%`,
                              height: '100%',
                              background: 'var(--gold-dim)',
                            }}
                          />
                        </div>
                      )}
                      <div
                        style={{
                          width: 28,
                          height: 36,
                          borderRadius: 3,
                          overflow: 'hidden',
                          flexShrink: 0,
                          background: 'var(--bg-deep)',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                        }}
                      >
                        {book.has_thumbnail ? (
                          <LazyImg
                            src={mediaUrl(`/books/${book.id}/thumbnail`)}
                            alt=""
                            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                          />
                        ) : (
                          <span
                            aria-hidden="true"
                            style={{ fontSize: 14, color: 'var(--text-muted)' }}
                          >
                            📄
                          </span>
                        )}
                      </div>
                      <div style={{ minWidth: 0 }}>
                        <div
                          style={{
                            fontSize: 13,
                            fontWeight: 500,
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            maxWidth: 170,
                          }}
                        >
                          {book.title}
                        </div>
                        {progress > 0 && (
                          <div style={{ fontSize: 11, color: 'var(--gold-dim)', marginTop: 2 }}>
                            {/* "p. 12 / 300" is read aloud as "p twelve slash three
                                hundred"; a screen reader gets the words instead. */}
                            <span aria-hidden="true">
                              {t('common.pageRange', { page: lastPage, total })}
                            </span>
                            <span className="sr-only">
                              {t('a11y.readingProgress', { page: lastPage, total })}
                            </span>
                          </div>
                        )}
                      </div>
                    </Link>
                    <button
                      onClick={() => {
                        removeRecentBook(book.id)
                        setRecentBooks(getRecentBooks())
                      }}
                      title={t('library.removeFromRecent')}
                      aria-label={t('a11y.removeFromRecent', { title: book.title })}
                      style={{
                        position: 'absolute',
                        top: 4,
                        right: 4,
                        background: 'none',
                        border: 'none',
                        cursor: 'pointer',
                        color: 'var(--text-muted)',
                        fontSize: 12,
                        lineHeight: 1,
                        padding: '1px 3px',
                        borderRadius: 3,
                        transition: 'color 0.15s',
                      }}
                      onMouseEnter={(e) => {
                        e.currentTarget.style.color = 'var(--text)'
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.color = 'var(--text-muted)'
                      }}
                    >
                      <span aria-hidden="true">✕</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </section>
        )}

        {/* Special collections (System-Agnostic + One-Page RPGs) — kept at the top
          for quick access, shown as compact chips rather than full image cards. */}
        {specialSystems.length > 0 && (
          <section aria-labelledby="special-collections-heading" style={{ marginBottom: 40 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 }}>
              <LuLibrary size={18} color="var(--gold-dim)" />
              <h2 id="special-collections-heading" style={{ fontSize: 22, margin: 0 }}>
                {t('library.agnosticTitle')}
              </h2>
            </div>
            <p
              style={{
                color: 'var(--text-dim)',
                fontSize: 15,
                fontFamily: 'Alegreya, serif',
                fontStyle: 'italic',
                marginBottom: 16,
              }}
            >
              {t('library.agnosticSubtitle')}
            </p>
            <ul
              role="list"
              className="card-list"
              style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}
            >
              {specialSystems.map((system) => (
                <li key={system.id}>
                  <AgnosticChip system={system} to={`${base}/system/${system.id}`} />
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* Game Systems */}
        {hasNormalSystems && (
          <>
            <div style={{ marginBottom: 24 }}>
              {/* The grouping toggle sits on the heading row, right-aligned: it
                  reshapes what the section *contains*, unlike the sort/filter
                  bar's controls which act on a fixed set of rows. */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: 12,
                  marginBottom: 8,
                }}
              >
                <h2 style={{ fontSize: 28, margin: 0 }}>{t(`${copy}.title`)}</h2>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 12,
                    flexWrap: 'wrap',
                    flex: '0 1 420px',
                    justifyContent: 'flex-end',
                  }}
                >
                  <SearchInput
                    inputRef={searchRef}
                    shortcut="/"
                    value={(activeFilters.search as string | undefined) || ''}
                    onChange={(v) =>
                      setSortFilter((s) => ({
                        ...s,
                        filters: { ...s.filters, search: v || undefined },
                      }))
                    }
                    placeholder={t(`${copy}.searchPlaceholder`)}
                    style={{ flex: '1 1 220px' }}
                  />
                  {hasContainers && (
                    <SystemGroupToggle
                      grouped={grouped}
                      onToggle={(next: boolean) => {
                        setGrouped(next)
                        saveUserPref('systemsGrouped', next)
                      }}
                    />
                  )}
                </div>
              </div>
              {/* Live, so narrowing the grid with a filter or the search box
                  tells a screen reader how many systems are left. */}
              <p
                aria-live="polite"
                aria-atomic="true"
                style={{
                  color: 'var(--text-dim)',
                  fontSize: 17,
                  fontFamily: 'Alegreya, serif',
                  fontStyle: 'italic',
                }}
              >
                {normalSystems.length === gridSystems.length
                  ? t(`${copy}.subtitle`, { count: normalSystems.length })
                  : t(`${copy}.subtitleFiltered`, {
                      count: normalSystems.length,
                      total: gridSystems.length,
                    })}
              </p>
            </div>

            <SystemSortFilterBar
              systems={gridSystems}
              tags={allTags}
              state={sortFilter}
              onChange={setSortFilter}
              saved={systemFilters}
              bulk={bulk}
              canEdit={canEdit}
              viewMode={viewMode}
              onCycleViewMode={cycleViewMode}
              showSearch={false}
            />

            {normalSystems.length > 0 ? (
              <SystemGrid
                systems={normalSystems}
                selectableIds={selectableIds}
                sortKey={sortKey}
                viewMode={viewMode}
                base={base}
                bulk={bulk}
              />
            ) : tagFiltered ? (
              <p style={{ color: 'var(--text-muted)', fontStyle: 'italic', marginBottom: 32 }}>
                {t('library.noTagMatch')}
              </p>
            ) : favOnly ? (
              <p style={{ color: 'var(--text-muted)', fontStyle: 'italic', marginBottom: 32 }}>
                {t('favorites.noFavoritesInView')}
              </p>
            ) : null}
          </>
        )}

        {/* Empty state when the library has no browsable systems at all */}
        {isEmptyLibrary && (
          <div style={{ marginBottom: 32 }}>
            <h2 style={{ fontSize: 28, marginBottom: 8 }}>{t(`${copy}.title`)}</h2>
            <p
              style={{
                color: 'var(--text-dim)',
                fontSize: 17,
                fontFamily: 'Alegreya, serif',
                fontStyle: 'italic',
              }}
            >
              {t(`${copy}.subtitle`, { count: 0 })}
            </p>
            {isArmory && (
              <p style={{ color: 'var(--text-muted)', fontSize: 14, maxWidth: 640 }}>
                {t('armory.emptyHint')}
              </p>
            )}
          </div>
        )}
      </div>

      {bulk.bulkMode && (
        <BulkActionBar
          count={bulk.count}
          onApplyTags={library.applyTags}
          onBulkEdit={() => setShowBulkEdit(true)}
          onDone={bulk.exit}
          applying={library.applying}
        />
      )}

      {showBulkEdit && (
        // Read whole first: the rows above hold only the start of each
        // description, and saving one of those would cut the real text.
        <SystemBulkEdit
          ids={library.selectedSystems.map((s) => s.id)}
          onClose={() => setShowBulkEdit(false)}
          onSaved={(edited) => {
            library.applyEdits(edited)
            setShowBulkEdit(false)
          }}
        />
      )}
    </div>
  )
}
