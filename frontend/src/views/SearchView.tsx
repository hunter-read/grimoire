import {
  useState,
  useCallback,
  useRef,
  useMemo,
  useEffect,
  type ChangeEvent,
  type ReactNode,
} from 'react'
import { useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  LuSearch,
  LuMap,
  LuMusic,
  LuBox,
  LuUser,
  LuBookOpen,
  LuChevronDown,
  LuChevronRight,
  LuInfo,
} from 'react-icons/lu'
import api, { compendium as compendiumApi, type Schema } from '../api'
import CompendiumSection from '../components/search/CompendiumSection'
import Spinner from '../components/Spinner'
import { PAGE_SPINNER_SIZE } from '../components/spinnerVariants'
import BulkActionBar from '../components/BulkActionBar'
import BulkToggleButton from '../components/BulkToggleButton'
import SelectableCard from '../components/SelectableCard'
import { useAuth } from '../context/AuthContext'
import useBulkMerge from '../hooks/useBulkMerge'
import useMixedSelection from '../hooks/useMixedSelection'
import BookGroup, { type SearchBookGroup } from '../components/search/BookGroup'
import BookMatchCard from '../components/search/BookMatchCard'
import ResultCard from '../components/search/ResultCard'
import SearchHelp from '../components/search/SearchHelp'
import { shouldAutoCollapse } from '../utils/autoCollapse'
import { sectionHeadStyle, controlStyle } from '../components/search/searchStyles'
import usePageTitle from '../hooks/usePageTitle'

type SearchResults = Schema<'SearchResponse'>
type CompendiumResult = Schema<'CompendiumSearchResult'>

// Audio carries an embedded track title; the rest are named by their filename.
const resultTitle = (item: { title?: string | null; filename: string }) =>
  item.title || item.filename

export default function SearchView() {
  const { t } = useTranslation()
  const [searchParams, setSearchParams] = useSearchParams()
  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [results, setResults] = useState<SearchResults | null>(null)
  // Compendium entries (issue #835), asked for beside the library search. A
  // compendium that will not answer just adds nothing.
  const [compendiumResults, setCompendiumResults] = useState<CompendiumResult[]>([])
  const searchId = useRef(0)
  const [searching, setSearching] = useState(false)
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})
  const [systemFilter, setSystemFilter] = useState('')
  const [sortBy, setSortBy] = useState('relevance')
  const [helpOpen, setHelpOpen] = useState(false)
  const timerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const inputRef = useRef<HTMLInputElement>(null)
  const helpButtonRef = useRef<HTMLButtonElement>(null)
  // Select mode exists for Merge (issue #589), which is admin-only: two copies
  // of a book often turn up side by side in the same search.
  const isAdmin = useAuth()?.user?.role === 'admin'
  const selection = useMixedSelection()
  const { bulk } = selection
  const merge = useBulkMerge(selection.selected, (outcome) => {
    selection.forget(outcome.removedIds)
    doSearch(query)
  })
  usePageTitle(t('nav.search'))
  // Every result is an item of its section's list, so a screen reader says how
  // many a section holds and where each result sits in it.
  const selectable = (type: string, id: string, label: string, card: ReactNode) => (
    <li key={`${type}-${id}`}>
      <SelectableCard
        active={bulk.bulkMode}
        selected={selection.isSelected(type, id)}
        label={label}
        onToggle={(mods) => selection.toggle(type, id, mods)}
      >
        {card}
      </SelectableCard>
    </li>
  )

  // Every search is numbered, and only the newest one's answers are kept. A
  // query on a common word can take seconds while a field search takes
  // milliseconds, so an older search often answers last; left unchecked, its
  // results replaced the newer ones under a box that no longer asked for them.
  const doSearch = useCallback((q: string) => {
    const current = ++searchId.current
    const latest = () => current === searchId.current
    if (q.length < 2) {
      setResults(null)
      setCompendiumResults([])
      // The search still running will not answer now, so nothing else stops it.
      setSearching(false)
      return
    }
    setSearching(true)
    compendiumApi
      .search(q)
      .then((r) => latest() && setCompendiumResults(r.results || []))
      .catch(() => latest() && setCompendiumResults([]))
    api
      .get(`/search?q=${encodeURIComponent(q)}`)
      .then((r) => {
        if (!latest()) return
        setResults(r)
        setSystemFilter('')
        setSearching(false)
      })
      .catch(() => {
        if (latest()) setSearching(false)
      })
  }, [])

  // Run the search immediately on mount if the URL already has a query (e.g. back navigation).
  useEffect(() => {
    const initial = searchParams.get('q')
    if (initial && initial.length >= 2) doSearch(initial)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const runQuery = (v: string) => {
    setQuery(v)
    setSearchParams(v ? { q: v } : {}, { replace: true })
    clearTimeout(timerRef.current)
    // Too short to search: clear now rather than after the debounce, so a
    // search still running cannot land its results under the emptied box.
    if (v.length < 2) doSearch(v)
    else timerRef.current = setTimeout(() => doSearch(v), 350)
  }

  const handleInput = (e: ChangeEvent<HTMLInputElement>) => runQuery(e.target.value)

  // Clicking an example in the help popover puts it in the box and runs it —
  // the syntax is learned by seeing its results, not by being told about it.
  const insertExample = (example: string) => {
    runQuery(example)
    setHelpOpen(false)
    inputRef.current?.focus()
  }

  // Collect distinct game systems from book and compendium results for the
  // filter dropdown
  const availableSystems = useMemo(() => {
    if (!results) return []
    const seen = new Map<string, string>()
    for (const r of results.results || []) {
      if (r.game_system_id && !seen.has(r.game_system_id)) {
        seen.set(r.game_system_id, r.game_system)
      }
    }
    for (const entry of compendiumResults) {
      for (const system of entry.systems || []) {
        if (!seen.has(system.id)) seen.set(system.id, system.name)
      }
    }
    return [...seen.entries()]
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.name.localeCompare(b.name))
  }, [results, compendiumResults])

  // Filter + sort + group book results client-side
  const groupedBooks = useMemo((): SearchBookGroup[] => {
    if (!results?.results) return []

    const books = systemFilter
      ? results.results.filter((r) => r.game_system_id === systemFilter)
      : results.results

    // Group pages by book. The group keeps what a hit's page prefetch needs
    // (issue #640), which is the same for every hit in the book.
    const byBook = new Map<string, SearchBookGroup>()
    for (const r of books) {
      let group = byBook.get(r.id)
      if (!group) {
        group = {
          id: r.id,
          title: r.title,
          game_system: r.game_system,
          content_token: r.content_token,
          mime_type: r.mime_type,
          page_count: r.page_count,
          pages: [],
        }
        byBook.set(r.id, group)
      }
      group.pages.push({ page_number: r.page_number, snippet: r.snippet })
    }

    const groups = [...byBook.values()]

    if (sortBy === 'title') {
      groups.sort((a, b) => a.title.localeCompare(b.title))
    }
    // sortBy === 'relevance' keeps insertion order, which reflects FTS rank from backend

    return groups
  }, [results, systemFilter, sortBy])

  // Title matches respect the system dropdown too (see the render below), so
  // the count is computed from the same filtered list rather than the raw one.
  const matchedBookCount = systemFilter
    ? (results?.book_matches ?? []).filter((b) => b.game_system_id === systemFilter).length
    : (results?.book_matches?.length ?? 0)

  // The System filter narrows compendium entries too, and an entry then opens
  // in the system that was picked.
  const shownCompendium = useMemo(
    () =>
      systemFilter
        ? compendiumResults
            .filter((entry) => (entry.systems || []).some((s) => s.id === systemFilter))
            .map((entry) => ({
              ...entry,
              systems: (entry.systems || []).filter((s) => s.id === systemFilter),
            }))
        : compendiumResults,
    [compendiumResults, systemFilter]
  )

  const totalFiltered =
    shownCompendium.length +
    matchedBookCount +
    groupedBooks.reduce((s, g) => s + g.pages.length, 0) +
    (results?.maps?.length ?? 0) +
    (results?.tokens?.length ?? 0) +
    (results?.audio?.length ?? 0) +
    (results?.models?.length ?? 0)

  // A long result list starts with its sections and book groups collapsed, so
  // the headers (with their counts) are the overview; anything the user has
  // toggled keeps their choice. See autoCollapse.ts.
  const pageHitCount = groupedBooks.reduce((n, g) => n + g.pages.length, 0)
  const sectionCounts = [
    matchedBookCount + groupedBooks.length,
    results?.maps?.length ?? 0,
    results?.tokens?.length ?? 0,
    results?.audio?.length ?? 0,
    results?.models?.length ?? 0,
    shownCompendium.length,
  ].filter((n) => n > 0)
  const resultCount =
    matchedBookCount + pageHitCount + sectionCounts.slice(1).reduce((n, c) => n + c, 0)
  const autoCollapsed: Record<string, boolean> = {}
  if (shouldAutoCollapse(resultCount, sectionCounts.length)) {
    for (const key of ['books', 'compendium', 'maps', 'tokens', 'audio', 'models']) {
      autoCollapsed[key] = true
    }
  }
  if (shouldAutoCollapse(pageHitCount, groupedBooks.length)) {
    for (const g of groupedBooks) autoCollapsed[`book-${g.id}`] = true
  }
  const shownCollapsed: Record<string, boolean> = { ...autoCollapsed, ...collapsed }
  const toggleSection = (key: string) =>
    setCollapsed((prev) => ({ ...prev, [key]: !shownCollapsed[key] }))

  return (
    <div
      className="fade-in"
      style={{
        padding: 'clamp(20px, 4vw, 32px) clamp(16px, 4vw, 40px)',
        maxWidth: 1000,
        width: '100%',
        margin: '0 auto',
        boxSizing: 'border-box',
      }}
    >
      <h1 style={{ fontSize: 28, marginTop: 0, marginBottom: 24 }}>{t('search.title')}</h1>

      {/* A search landmark, so a screen reader can jump straight to the box. */}
      <div role="search" style={{ position: 'relative', marginBottom: 28 }}>
        <input
          id="search-view-input"
          type="text"
          enterKeyHint="search"
          autoComplete="off"
          value={query}
          onChange={handleInput}
          placeholder={t('search.placeholder')}
          aria-label={t('search.ariaLabel')}
          ref={inputRef}
          style={{
            width: '100%',
            fontSize: 16,
            padding: '14px 76px 14px 20px',
            borderRadius: 10,
            border: '1px solid var(--border-control)',
            background: 'var(--bg-card)',
          }}
          autoFocus
        />
        <div
          style={{
            position: 'absolute',
            right: 14,
            top: 'calc(50% - 1px)',
            transform: 'translateY(-50%)',
            display: 'flex',
            alignItems: 'center',
            gap: 10,
          }}
        >
          <button
            ref={helpButtonRef}
            onClick={() => setHelpOpen((open) => !open)}
            aria-label={t('search.help.open')}
            aria-expanded={helpOpen}
            style={{
              background: 'none',
              border: 'none',
              padding: 0,
              cursor: 'pointer',
              display: 'flex',
              color: helpOpen ? 'var(--gold-dim)' : 'var(--text-muted)',
            }}
          >
            <LuInfo size={18} />
          </button>
          <span style={{ display: 'flex', pointerEvents: 'none' }}>
            {searching ? (
              <Spinner size={20} />
            ) : (
              <LuSearch size={18} style={{ color: 'var(--text-muted)' }} />
            )}
          </span>
        </div>
        {helpOpen && (
          <SearchHelp
            onClose={() => setHelpOpen(false)}
            onInsert={insertExample}
            triggerRef={helpButtonRef}
          />
        )}
      </div>

      {/* Said as a search runs and as it lands, since results replace each other
          under the user while they type. */}
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {searching
          ? t('a11y.searching')
          : results
            ? `${t('search.results', { count: totalFiltered, query: results.query })}${
                results.common_words_only ? `. ${t('search.commonWords')}` : ''
              }`
            : ''}
      </div>

      {results &&
        (() => {
          const maps = results.maps ?? []
          const tokens = results.tokens ?? []
          const audio = results.audio ?? []
          const models = results.models ?? []
          // Title matches respect the system dropdown like the page hits do,
          // so filtering to one system doesn't leave foreign books pinned on top.
          const bookMatches = systemFilter
            ? (results.book_matches ?? []).filter((b) => b.game_system_id === systemFilter)
            : (results.book_matches ?? [])

          return (
            <div>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 12,
                  flexWrap: 'wrap',
                  marginBottom: 20,
                }}
              >
                <span style={{ fontSize: 15, color: 'var(--text-muted)', marginRight: 'auto' }}>
                  {t('search.results', { count: totalFiltered, query: results.query })}
                </span>

                {isAdmin && totalFiltered > 0 && (
                  <BulkToggleButton
                    active={bulk.bulkMode}
                    onToggle={bulk.bulkMode ? bulk.exit : bulk.enter}
                    style={undefined}
                  />
                )}

                {availableSystems.length > 1 && (
                  <select
                    id="search-system-filter"
                    value={systemFilter}
                    onChange={(e) => setSystemFilter(e.target.value)}
                    aria-label={t('search.filterSystem')}
                    style={controlStyle}
                  >
                    <option value="">{t('search.allSystems')}</option>
                    {availableSystems.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                )}

                {results.results?.length > 0 && (
                  <select
                    id="search-sort"
                    value={sortBy}
                    onChange={(e) => setSortBy(e.target.value)}
                    aria-label={t('common.sort')}
                    style={controlStyle}
                  >
                    <option value="relevance">{t('search.sortRelevance')}</option>
                    <option value="title">{t('search.sortTitle')}</option>
                  </select>
                )}
              </div>

              {results.common_words_only && (
                <p style={{ fontSize: 14, color: 'var(--text-muted)', margin: '0 0 20px' }}>
                  {t('search.commonWords')}
                </p>
              )}

              {(bookMatches.length > 0 || groupedBooks.length > 0) && (
                <section style={{ marginBottom: 24 }}>
                  <h2 style={plainHeading}>
                    <button
                      onClick={() => toggleSection('books')}
                      aria-expanded={!shownCollapsed.books}
                      style={sectionHeadStyle}
                    >
                      {shownCollapsed.books ? (
                        <LuChevronRight size={14} />
                      ) : (
                        <LuChevronDown size={14} />
                      )}
                      <LuBookOpen size={14} /> {t('search.books')}
                      <span style={{ marginLeft: 'auto', fontSize: 12, fontWeight: 400 }}>
                        {bookMatches.length + groupedBooks.length}
                      </span>
                    </button>
                  </h2>
                  {!shownCollapsed.books && (
                    <ul role="list" className="card-list">
                      {bookMatches.map((book) =>
                        selectable(
                          'book',
                          book.id,
                          book.title,
                          <BookMatchCard key={`match-${book.id}`} book={book} />
                        )
                      )}
                      {groupedBooks.map((group) =>
                        selectable(
                          'book',
                          group.id,
                          group.title,
                          <BookGroup
                            key={group.id}
                            group={group}
                            collapsed={shownCollapsed}
                            onToggle={toggleSection}
                          />
                        )
                      )}
                    </ul>
                  )}
                </section>
              )}

              <CompendiumSection
                results={shownCompendium}
                collapsed={Boolean(shownCollapsed.compendium)}
                onToggle={() => toggleSection('compendium')}
              />

              {[
                { key: 'maps', items: maps, Icon: LuMap, type: 'map', path: 'maps' },
                { key: 'tokens', items: tokens, Icon: LuUser, type: 'token', path: 'tokens' },
                { key: 'audio', items: audio, Icon: LuMusic, type: 'audio', path: 'audio' },
                { key: 'models', items: models, Icon: LuBox, type: 'model', path: 'models' },
              ].map(({ key, items, Icon, type, path }) =>
                items.length > 0 ? (
                  <section key={key} style={{ marginBottom: 24 }}>
                    <h2 style={plainHeading}>
                      <button
                        onClick={() => toggleSection(key)}
                        aria-expanded={!shownCollapsed[key]}
                        style={sectionHeadStyle}
                      >
                        {shownCollapsed[key] ? (
                          <LuChevronRight size={14} />
                        ) : (
                          <LuChevronDown size={14} />
                        )}
                        <Icon size={14} /> {t(`search.${key}`)}
                        <span style={{ marginLeft: 'auto', fontSize: 12, fontWeight: 400 }}>
                          {items.length}
                        </span>
                      </button>
                    </h2>
                    {!shownCollapsed[key] && (
                      <ul role="list" className="card-list">
                        {items.map((item) =>
                          selectable(
                            type,
                            item.id,
                            resultTitle(item),
                            <ResultCard
                              key={item.id}
                              to={`/${path}/${item.id}`}
                              title={resultTitle(item)}
                              subtitle={item.relative_path}
                              tags={item.tags}
                              type={type}
                              id={item.id}
                              hasThumbnail={item.has_thumbnail}
                            />
                          )
                        )}
                      </ul>
                    )}
                  </section>
                ) : null
              )}

              {totalFiltered === 0 && !results.common_words_only && (
                <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}>
                  {t('search.noResults')}
                </div>
              )}
            </div>
          )
        })()}

      {/* Decorative: the search box and the live region already say so. */}
      {!results && searching && (
        <div style={{ textAlign: 'center', padding: 40 }}>
          <Spinner size={PAGE_SPINNER_SIZE} decorative />
        </div>
      )}

      {!results && !searching && (
        <div style={{ textAlign: 'center', padding: 40, color: 'var(--text-muted)' }}>
          <LuSearch size={48} style={{ marginBottom: 16, opacity: 0.3 }} />
          <p style={{ fontFamily: 'Alegreya, serif', fontStyle: 'italic', fontSize: 16 }}>
            {t('search.emptyHint')}
          </p>
          <p style={{ fontSize: 15, marginTop: 8 }}>{t('search.emptyHint2')}</p>
        </div>
      )}

      {bulk.bulkMode && <BulkActionBar count={bulk.count} {...merge.barProps} onDone={bulk.exit} />}
      {merge.dialog}
    </div>
  )
}

// A section heading that keeps the look of the toggle inside it.
const plainHeading = { margin: 0, font: 'inherit', color: 'inherit', letterSpacing: 'normal' }
