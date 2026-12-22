import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import SystemCard, { type SelectModifiers } from './SystemCard'
import IndexedLayout from '../thumbIndex/IndexedLayout'
import VirtualGrid from '../media/VirtualGrid'
import type { VirtualGridHandle } from '../media/VirtualGridRows'
import type { BulkSelection } from '../../hooks/useBulkSelection'
import type { ViewMode } from '../../hooks/useViewMode'
import focusItemAt from '../../utils/focusItemAt'
import { decadeKey, indexLetter } from '../../utils/thumbIndex'

type SystemSummary = Schema<'SystemSummary'>

// The grid's tracks and gutters per view mode: the narrowest a card may get
// (a list has one column whatever its width), and the space between cards.
const MIN_COLUMN: Record<ViewMode, number> = { card: 220, compact: 130, list: 0 }
const GAP: Record<ViewMode, number> = { card: 20, compact: 12, list: 8 }

// A card's height in each mode, for the rows not yet measured. A full card is
// its cover (capped at 240px) over a title, three lines of description and its
// tags; a compact one a 110px cover over one line; a list row a 48px thumbnail
// in its padding. Measured rows use their real height, so these only need to
// be close enough that the scrollbar and a first jump to a far letter are.
const ROW_ESTIMATE: Record<ViewMode, number> = { card: 400, compact: 145, list: 74 }

export interface SystemGridProps {
  /** The grid's systems, filtered and sorted. */
  systems: SystemSummary[]
  /** The ids a shift-click range runs over, in display order. */
  selectableIds: string[]
  /** The bar's sort, which decides what the letter rail indexes by. */
  sortKey: string
  viewMode: ViewMode
  /** Where a system's page lives: the Library or the Armory. */
  base: string
  bulk: Pick<BulkSelection<string>, 'bulkMode' | 'selectedIds' | 'toggleItem'>
}

/**
 * The Library's grid of game systems, with the letter rail beside it.
 *
 * Windowed: only the rows near the viewport are mounted, so a library of a few
 * thousand systems costs what a screenful does - filtering, re-sorting or
 * selecting a card no longer rebuilds every card. Because rows off screen do
 * not exist, the rail jumps by index (scrolling the grid there and focusing
 * the card once it draws) and works out the current letter from the first row
 * in view, rather than reading either from the DOM. A range selection runs
 * over `selectableIds`, the whole ordered list, not just the mounted cards.
 *
 * Find-in-page only reaches the mounted cards; the search box above the grid
 * is the way to find a system by name.
 */
export default function SystemGrid({
  systems,
  selectableIds,
  sortKey,
  viewMode,
  base,
  bulk,
}: SystemGridProps) {
  const { t, i18n } = useTranslation()
  const gridRef = useRef<VirtualGridHandle | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  // The last card on the first row in view: a letter whose first card shares
  // that row with the end of the letter before has been reached too.
  const [reached, setReached] = useState(0)
  const onFirstVisible = useCallback(
    (index: number, columns: number) => setReached(index + columns - 1),
    []
  )
  const compact = viewMode === 'compact'
  const list = viewMode === 'list'
  const { toggleItem, bulkMode, selectedIds } = bulk

  // One handler for every card, so a card whose selection did not change is
  // left alone when another one's does (SystemCard is memoised).
  const onToggleSelect = useCallback(
    (mods: SelectModifiers, id: string) =>
      // Parent containers are excluded from bulk actions, so they're left out
      // of the range list too - a shift-drag across one must not sweep it in.
      toggleItem(id, { ...mods, orderedIds: selectableIds }),
    [toggleItem, selectableIds]
  )

  const jumpTo = useCallback((index: number) => {
    gridRef.current?.scrollToItem(index)
    focusItemAt(wrapRef.current, index)
  }, [])

  const estimate = ROW_ESTIMATE[viewMode]
  const estimateRowHeight = useCallback(() => estimate, [estimate])

  return (
    <IndexedLayout
      items={systems}
      enabled={sortKey === 'name' || sortKey === 'year'}
      keyOf={(s) => (sortKey === 'year' ? decadeKey(s.year) : indexLetter(s.name, i18n?.language))}
      nameOf={(s) => s.name}
      scope="systems"
      railLabel={t('thumbIndex.jumpSystems')}
      describe={(run) => t('thumbIndex.systems', { count: run.count })}
      formatLabel={(label) => (label === '#' && sortKey === 'year' ? '?' : label)}
      reached={reached}
      onJumpTo={jumpTo}
      renderItems={(rows, anchorOf) => (
        <div ref={wrapRef}>
          <VirtualGrid
            items={rows}
            minColumn={MIN_COLUMN[viewMode]}
            gap={GAP[viewMode]}
            list={list}
            onFirstVisible={onFirstVisible}
            handleRef={gridRef}
            itemProps={anchorOf}
            estimateRowHeight={estimateRowHeight}
            // Per view mode: each lays its rows out at different heights.
            cacheKey={`systems:${base}:${viewMode}`}
            renderItem={(system) => (
              <SystemCard
                key={system.id}
                system={system}
                to={`${base}/system/${system.id}`}
                compact={compact}
                list={list}
                selectable={bulkMode}
                selected={selectedIds.has(system.id)}
                onToggleSelect={onToggleSelect}
              />
            )}
          />
        </div>
      )}
    />
  )
}
