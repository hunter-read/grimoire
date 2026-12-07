import { useTranslation } from 'react-i18next'
import SortFilterBar, { type SavedPreset, type SortFilterState } from '../library/SortFilterBar'
import BulkToggleButton from '../BulkToggleButton'
import ViewModeToggle from '../ViewModeToggle'
import type { ViewMode } from '../../hooks/useViewMode'
import type { ShelfFacets } from '../../hooks/useShelf'
import { titleCaseTag } from '../../hooks/useTagLabels'
import { RECENTLY_ADDED_DAYS } from '../../utils/recentlyAdded'
import type { BookFilter } from './systemDetailHelpers'

export interface SystemBookFilterBarProps {
  bookFilter: BookFilter
  onChange: (next: SortFilterState) => void
  /** The shelf's tags, genres and product-code prefixes, from the server. */
  facets: ShelfFacets
  /** Shared-tag display labels for book tags (filter values match on internal key). */
  bookTagLabels: Record<string, string>
  isEditor: boolean
  bulkMode: boolean
  onToggleBulk: () => void
  viewMode: ViewMode
  onCycleViewMode: () => void
  saved: SavedPreset[]
  onSavePreset: (name: string, opts?: unknown) => void
  onSetDefault: (...args: unknown[]) => void
  onDeletePreset: (...args: unknown[]) => void
}

/**
 * The system shelf's single sticky toolbar row: sort + filters on the left,
 * multi-select and view-mode on the right (#255). Extracted from
 * SystemDetailView.
 */
export default function SystemBookFilterBar({
  bookFilter,
  onChange,
  facets,
  bookTagLabels,
  isEditor,
  bulkMode,
  onToggleBulk,
  viewMode,
  onCycleViewMode,
  saved,
  onSavePreset,
  onSetDefault,
  onDeletePreset,
}: SystemBookFilterBarProps) {
  const { t } = useTranslation()

  // Sort + filter options for the books SortFilterBar.
  const bookSortOptions = [
    { value: 'title', label: t('sortFilter.sortTitle') },
    { value: 'year', label: t('sortFilter.sortYear') },
    { value: 'page_count', label: t('sortFilter.sortPageCount') },
    { value: 'size', label: t('sortFilter.sortSize') },
    { value: 'product_code', label: t('sortFilter.sortProductCode') },
    { value: 'added_at', label: t('sortFilter.sortAddedAt'), defaultOrder: 'desc' },
  ]
  const bookGenreOptions = facets.genres.map((g) => ({ value: g, label: g }))
  // Product codes are unique per book, so the filter offers their publisher
  // prefixes ("PZO", "TSR") plus the has/has-no-code sentinels (issue #479).
  const bookProductCodeOptions = facets.product_code_prefixes.map((p) => ({
    value: p,
    label: `${p}…`,
  }))
  const bookTagOptions = [...new Set(facets.tags.map((tg) => tg.toLowerCase()))].map((tg) => ({
    value: tg,
    label: bookTagLabels[tg] || titleCaseTag(tg),
  }))

  return (
    <SortFilterBar
      sticky
      state={bookFilter}
      onChange={onChange}
      sortOptions={bookSortOptions}
      showSearch={false}
      trailing={
        <>
          {isEditor && <BulkToggleButton active={bulkMode} onToggle={onToggleBulk} />}
          <ViewModeToggle mode={viewMode} onCycle={onCycleViewMode} style={toolBtnStyle} />
        </>
      }
      selectFilters={[
        {
          key: 'genres',
          label: t('sortFilter.filterGenre'),
          allLabel: t('sortFilter.allGenres'),
          options: bookGenreOptions,
        },
        {
          key: 'productCode',
          label: t('sortFilter.filterProductCode'),
          allLabel: t('sortFilter.allProductCodes'),
          options: bookProductCodeOptions,
        },
      ]}
      queryFilters={[
        {
          key: 'tags',
          label: t('sortFilter.filterTags'),
          emptyLabel: t('sortFilter.noTags'),
          options: bookTagOptions,
        },
      ]}
      toggleFilters={[
        { key: 'favorites', label: t('sortFilter.filterFavorites'), boolean: true },
        {
          key: 'recent',
          label: t('sortFilter.filterRecent', { days: RECENTLY_ADDED_DAYS }),
          boolean: true,
        },
        { key: 'explicit', label: t('sortFilter.filterExplicit') },
      ]}
      saved={saved}
      onSavePreset={onSavePreset}
      onSetDefault={onSetDefault}
      onDeletePreset={onDeletePreset}
    />
  )
}

const toolBtnStyle = {
  padding: '6px 12px',
  borderRadius: 6,
  fontSize: 13,
  background: 'var(--bg-card)',
  color: 'var(--text-dim)',
  border: '1px solid var(--border)',
  cursor: 'pointer',
  flexShrink: 0,
}
