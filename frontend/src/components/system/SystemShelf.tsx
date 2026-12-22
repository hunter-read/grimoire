import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuFolderOpen } from 'react-icons/lu'
import type { Schema } from '../../api'
import Spinner from '../Spinner'
import LoadMoreSentinel from '../LoadMoreSentinel'
import type { SavedPreset, SortFilterState } from '../library/SortFilterBar'
import type { ViewMode } from '../../hooks/useViewMode'
import type { Shelf } from '../../hooks/useShelf'
import type { SystemSearchResults as SearchResponse } from '../../hooks/useSystemSearch'
import type { ShelfCollapse } from '../../hooks/useShelfCollapse'
import SystemBookFilterBar from './SystemBookFilterBar'
import SystemSearchResults from './SystemSearchResults'
import SystemCategorySection from './SystemCategorySection'
import CategoryBookItem from './CategoryBookItem'
import type { ShelfDownload } from './BookFolderGroup'
import type { FolderOrder } from './ShelfNodeBody'
import type { BookFilter, SetState } from './systemDetailHelpers'

type System = Schema<'SystemDetail'>
type Book = Schema<'BookOut'>

export interface SystemShelfProps {
  system: System
  shelfData: Shelf
  searchResults: SearchResponse | null
  searching: boolean
  matchedBooks: Book[]
  bookFilter: BookFilter
  onBookFilterChange: (next: SortFilterState) => void
  savedBookFilters: SavedPreset[]
  onSavePreset: (name: string, opts?: unknown) => void
  onSetDefault: (...args: unknown[]) => void
  onDeletePreset: (...args: unknown[]) => void
  isEditor: boolean
  bulkMode: boolean
  onToggleBulk: () => void
  selectedBookIds: Set<string>
  onToggleBook: (id: string, mods?: { shift?: boolean; meta?: boolean }) => void
  viewMode: ViewMode
  onCycleViewMode: () => void
  grouped: boolean
  orderedCatKeys: string[]
  folderOrder: FolderOrder
  collapse: ShelfCollapse
  bookFolderTags: Record<string, string[]>
  editingFolderKey: string | null
  onEditFolder: (fullPath: string | null) => void
  onSaveBookFolderTags: (path: string, tags: string[]) => void
  editingBookId: string | null
  setEditingBookId: SetState<string | null>
  onSaveBook: (bookId: string, updated: Partial<Book>) => void
  onVariantsChanged: (newMainId?: string | null) => void
  onDownload: (download: ShelfDownload) => void
}

/**
 * The books part of the system page: the sort/filter bar, then the shelf
 * grouped by category or as one flat list. A container shows it under its
 * systems too. Extracted from SystemDetailView.
 */
export default function SystemShelf({
  system,
  shelfData,
  searchResults,
  searching,
  matchedBooks,
  bookFilter,
  onBookFilterChange,
  savedBookFilters,
  onSavePreset,
  onSetDefault,
  onDeletePreset,
  isEditor,
  bulkMode,
  onToggleBulk,
  selectedBookIds,
  onToggleBook,
  viewMode,
  onCycleViewMode,
  grouped,
  orderedCatKeys,
  folderOrder,
  collapse,
  bookFolderTags,
  editingFolderKey,
  onEditFolder,
  onSaveBookFolderTags,
  editingBookId,
  setEditingBookId,
  onSaveBook,
  onVariantsChanged,
  onDownload,
}: SystemShelfProps) {
  const { t } = useTranslation()
  const { facets, shelf, pages, loadNode } = shelfData
  const { collapsedCats, collapsedSubfolders, toggleCat, toggleSubfolder } = collapse

  // Every tag, category, genre and product code on the shelf - for the editors'
  // suggestions and the filter menus - from the server, since only some of the
  // books are ever loaded.
  const allTags = facets.tags
  const existingCategories = facets.categories

  const bookFilters = bookFilter.filters || {}
  // For the empty-state copy.
  const favOnly = bookFilters.favorites === true

  // Book view mode → layout flags shared with BookRow / BookFolderGroup.
  const card = viewMode === 'card'
  const compact = viewMode === 'compact'
  const list = viewMode === 'list'

  // Container for a list of books in the current view mode.
  const booksContainerStyle: CSSProperties = list
    ? { display: 'flex', flexDirection: 'column', gap: 8 }
    : {
        display: 'grid',
        gridTemplateColumns: `repeat(auto-fill, minmax(${compact ? '140px' : '200px'}, 1fr))`,
        gap: compact ? 12 : 16,
      }

  // Nothing matches the filters (or the shelf is empty).
  const noBooks = shelfData.matchCount === 0

  // What a screen reader hears when the list below changes under it: the
  // in-system search's progress and outcome, or else how many books the
  // filters leave. Sighted users see the list change; this says it out loud.
  const commonWordsNote = searchResults?.common_words_only ? t('search.commonWords') : ''
  const searchSummary =
    matchedBooks.length > 0 || searchResults?.results.length
      ? t('a11y.searchSummary', {
          books: matchedBooks.length,
          pages: searchResults?.results.length ?? 0,
        })
      : // Page text was not searched, so "nothing found" would mislead.
        !commonWordsNote && t('systemDetail.noResultsFound')
  const listStatus = searching
    ? t('a11y.searching')
    : searchResults
      ? [searchSummary, commonWordsNote].filter(Boolean).join(' ')
      : shelfData.matchCount != null
        ? t('a11y.booksShown', { count: shelfData.matchCount })
        : ''

  return (
    <>
      {/* Single sticky toolbar row: sort + filters on the left, multi-select
            and view-mode on the right (#255). Hidden while showing in-book
            search results, which have their own layout. */}
      {!searchResults && (
        <SystemBookFilterBar
          bookFilter={bookFilter}
          onChange={onBookFilterChange}
          facets={facets}
          isEditor={isEditor}
          bulkMode={bulkMode}
          onToggleBulk={onToggleBulk}
          viewMode={viewMode}
          onCycleViewMode={onCycleViewMode}
          saved={savedBookFilters}
          onSavePreset={onSavePreset}
          onSetDefault={onSetDefault}
          onDeletePreset={onDeletePreset}
        />
      )}

      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {listStatus}
      </div>

      <SystemSearchResults
        searchResults={searchResults}
        matchedBooks={matchedBooks}
        booksContainerStyle={booksContainerStyle}
        card={card}
        compact={compact}
      />

      {/* Books, grouped by category (default) or as one flat sorted list. */}
      {!searchResults &&
        grouped &&
        orderedCatKeys.map((cat) => (
          <SystemCategorySection
            key={cat}
            cat={cat}
            node={shelf[cat]}
            pages={pages}
            onLoadNode={loadNode}
            folderOrder={folderOrder}
            system={system}
            isCollapsed={collapsedCats.has(cat)}
            onToggleCat={() => toggleCat(cat)}
            collapsedSubfolders={collapsedSubfolders}
            onToggleSubfolder={toggleSubfolder}
            bookFolderTags={bookFolderTags}
            editingFolderKey={editingFolderKey}
            onEditFolder={onEditFolder}
            onSaveBookFolderTags={onSaveBookFolderTags}
            editingBookId={editingBookId}
            setEditingBookId={setEditingBookId}
            allTags={allTags}
            existingCategories={existingCategories}
            systemGenres={system.genres || []}
            card={card}
            compact={compact}
            list={list}
            booksContainerStyle={booksContainerStyle}
            isEditor={isEditor}
            onSaveBook={onSaveBook}
            onVariantsChanged={onVariantsChanged}
            onDownload={onDownload}
            bulkMode={bulkMode}
            selectedBookIds={selectedBookIds}
            onToggleBook={onToggleBook}
          />
        ))}

      {!searchResults && !grouped && shelfData.flatBooks.length > 0 && (
        <ul role="list" className="card-list" style={booksContainerStyle}>
          {shelfData.flatBooks.map((book) => (
            <CategoryBookItem
              key={book.id}
              book={book}
              card={card}
              compact={compact}
              list={list}
              editingBookId={editingBookId}
              setEditingBookId={setEditingBookId}
              allTags={allTags}
              existingCategories={existingCategories}
              systemGenres={system.genres || []}
              isEditor={isEditor}
              onSaveBook={onSaveBook}
              onVariantsChanged={onVariantsChanged}
              bulkMode={bulkMode}
              selectedBookIds={selectedBookIds}
              onToggleBook={onToggleBook}
            />
          ))}
        </ul>
      )}

      {/* The flat list pages in as its end scrolls near (issue #221). */}
      {!searchResults && !grouped && (
        <>
          {shelfData.flatLoading && (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 16 }}>
              <Spinner size={20} />
            </div>
          )}
          <LoadMoreSentinel
            active={shelfData.flatHasMore && !shelfData.flatLoading}
            count={shelfData.flatBooks.length}
            onVisible={shelfData.loadMoreFlat}
          />
        </>
      )}

      {!searchResults && noBooks && (
        <div style={{ textAlign: 'center', padding: 60, color: 'var(--text-muted)' }}>
          <LuFolderOpen size={48} style={{ marginBottom: 16, opacity: 0.4 }} />
          <p>{favOnly ? t('favorites.noFavoritesInView') : t('systemDetail.noBooks')}</p>
        </div>
      )}
    </>
  )
}
