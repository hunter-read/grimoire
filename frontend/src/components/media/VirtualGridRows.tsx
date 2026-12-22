import {
  isValidElement,
  useCallback,
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
} from 'react'
import type { HTMLAttributes, MutableRefObject, ReactNode, RefObject } from 'react'
import { useVirtualizer, type VirtualItem } from '@tanstack/react-virtual'

// How many rows beyond the visible range to keep mounted on each side. Enough
// that normal scrolling never reaches an unrendered row, small enough that the
// mounted set stays a few screens rather than a whole collection.
const OVERSCAN = 3

// Rows are measured, but the virtualizer needs a starting guess before anything
// has been laid out. Only the first paint depends on it.
const ESTIMATED_ROW_HEIGHT = 240

// How much of the scroller's top the sticky sort/filter bar covers. A row
// scrolled to lands below it, and a row hidden under it is not "in view".
const STICKY_TOP = 80

/**
 * Column count for a `repeat(auto-fill, minmax(min, 1fr))` grid of `width`.
 *
 * Mirrors what the grid itself does: fit as many whole tracks of at least `min`
 * as there is room for, counting the gutters that sit *between* them.
 */
export function columnsFor(width: number | undefined, min: number, gap: number): number {
  if (!width || !min) return 1
  return Math.max(1, Math.floor((width + gap) / (min + gap)))
}

/** A grid's measured rows, kept after it unmounts (see `cacheKey`). */
interface RowSnapshot {
  columns: number
  rows: number
  items: VirtualItem[]
}

// Measured row heights per `cacheKey`, so a grid mounted again (the reader came
// back from a system) knows how tall every row it measured before really is.
// One entry per grid kind, and a page holds a handful, so this never grows.
const snapshots = new Map<string, RowSnapshot>()

/** Forget every grid's measured rows. For tests. */
export function clearRowSnapshots(): void {
  snapshots.clear()
}

/** Height of a row for `width`, used for rows not yet measured. */
function estimateFor(
  estimate: ((columnWidth: number) => number) | undefined,
  width: number,
  columns: number,
  gap: number
): number {
  if (!estimate || !width) return ESTIMATED_ROW_HEIGHT
  // Each row pads its bottom by the gap, which is what separates the rows.
  return estimate((width - gap * (columns - 1)) / columns) + gap
}

/** What a caller can ask of a mounted grid (VirtualGrid's `handleRef`). */
export interface VirtualGridHandle {
  /** Scroll so the row holding item `index` (of `items`) sits at the top. */
  scrollToItem: (index: number) => void
}

/** VirtualGrid's props. */
export interface VirtualGridProps<T> {
  /** The full ordered list. */
  items: T[]
  /** Renders one item. */
  renderItem: (item: T, index: number, items: T[]) => ReactNode
  /** The grid's `gridMin` for the current card size, in px. */
  minColumn: number
  /** Gutter between rows and columns, in px. */
  gap?: number
  /** One item per row (no tiling); `minColumn` is then unused. */
  list?: boolean
  /** Where `items` starts in the whole list, when it was opened part-way. */
  indexOffset?: number
  /** The whole list's length, when more of it exists than `items`. */
  setSize?: number
  /**
   * Told the first item in view (an index into `items`) as the reader scrolls,
   * and how many items share its row.
   */
  onFirstVisible?: (index: number, columns: number) => void
  /** Filled with the grid's VirtualGridHandle while it is mounted. */
  handleRef?: MutableRefObject<VirtualGridHandle | null>
  /**
   * Extra attributes for an item's cell (an id the letter rail links to).
   * Rows off screen are not in the DOM, so nothing may rely on finding them.
   */
  itemProps?: (item: T) => HTMLAttributes<HTMLDivElement> | undefined
  /**
   * A card's height for a column `columnWidth` px wide, for the rows not yet
   * measured. The closer it is, the truer the scrollbar and the first jump to
   * a far row; measured rows always use their real height.
   */
  estimateRowHeight?: (columnWidth: number) => number
  /**
   * Keep the rows' measured heights under this key when the grid unmounts, and
   * start from them when one mounts again with the same rows and columns. The
   * saved scroll offset then means the same row it did, so going back to a
   * long list lands where the reader left it rather than where the estimates
   * would put that offset.
   */
  cacheKey?: string
}

interface Props<T> extends VirtualGridProps<T> {
  scrollEl: HTMLElement | null
  /** The container's width when the grid mounted, before any observer reports. */
  initialWidth?: number
  containerRef: RefObject<HTMLDivElement | null>
}

/**
 * The windowed rows themselves. Split out from `VirtualGrid` because the
 * virtualizer must not exist before its scroll element does — see the note
 * there — and a component cannot create a hook conditionally.
 *
 * `scrollEl` is the resolved scrolling ancestor (or null when the document
 * scrolls), and `containerRef` is the wrapper `VirtualGrid` already owns.
 */
export default function VirtualGridRows<T>({
  items,
  renderItem,
  minColumn,
  gap = 16,
  list = false,
  indexOffset = 0,
  setSize,
  onFirstVisible,
  handleRef,
  itemProps,
  estimateRowHeight,
  cacheKey,
  scrollEl,
  initialWidth = 0,
  containerRef,
}: Props<T>) {
  const [width, setWidth] = useState(initialWidth)

  // Column count follows the container's width, not the window's: the gallery
  // sits inside a max-width column beside a collapsible sidebar, so the window
  // is not what decides how many cards fit.
  useLayoutEffect(() => {
    const el = containerRef.current
    if (!el) return undefined
    const measure = () => setWidth(el.clientWidth)
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
    // containerRef is owned by VirtualGrid and stable for this component's
    // lifetime; listed so the rule can see that, not because it ever changes.
  }, [containerRef])

  const columns = list ? 1 : columnsFor(width, minColumn, gap)
  const rowCount = Math.ceil(items.length / columns)

  // Read once, on mount: the virtualizer applies its initial cache only then.
  const [restored] = useState(() => {
    const saved = cacheKey ? snapshots.get(cacheKey) : undefined
    return saved && saved.columns === columns && saved.rows === rowCount ? saved.items : []
  })

  const virtualizer = useVirtualizer({
    count: rowCount,
    getScrollElement: () => scrollEl,
    // The virtualizer attaches to the scroll element on its first update and
    // immediately re-applies the offset it believes it is at. That offset
    // defaults to 0 and it has never observed a real one, so the re-apply is a
    // literal `scrollTo({top: 0})` on the page — which is what threw the
    // gallery to the top every time a folder was expanded, since expanding
    // mounts a grid. Seeding from the element's real position makes the
    // re-apply land where the page already is, i.e. a no-op.
    initialOffset: () => scrollEl?.scrollTop ?? 0,
    estimateSize: () => estimateFor(estimateRowHeight, width, columns, gap),
    initialMeasurementsCache: restored,
    overscan: OVERSCAN,
    // The grid is not at the top of the scroller — a header, toolbar and any
    // folders above it come first — so rows are offset by wherever the
    // container actually starts.
    scrollMargin: containerRef.current?.offsetTop ?? 0,
    // A row scrolled to (a jump from the letter rail) lands clear of the
    // sticky sort/filter bar rather than underneath it.
    scrollPaddingStart: STICKY_TOP,
  })

  // Something above opening, closing or loading moves the grid without a scroll
  // and without a render here, leaving the rows worked out for where it was. Any
  // such change resizes a box the two share, so those are what is watched.
  const [, moved] = useReducer((n: number) => n + 1, 0)
  useEffect(() => {
    const el = containerRef.current
    if (!el || typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(() => {
      if (el.offsetTop !== virtualizer.options.scrollMargin) moved()
    })
    for (let box = el.parentElement; box && box !== scrollEl; box = box.parentElement) {
      ro.observe(box)
    }
    return () => ro.disconnect()
  }, [containerRef, scrollEl, virtualizer])

  // A column-count change moves every item to a different row, so the measured
  // heights no longer describe the rows they were taken from. Not on mount: the
  // rows start with their real column count, and measuring again there would
  // drop the heights restored from `cacheKey`.
  const measuredColumns = useRef(columns)
  useEffect(() => {
    if (measuredColumns.current === columns) return
    measuredColumns.current = columns
    virtualizer.measure()
  }, [columns, virtualizer])

  // Kept current for the unmount below, which must save what the rows are now.
  const shape = useRef({ columns, rows: rowCount })
  shape.current = { columns, rows: rowCount }
  useEffect(() => {
    if (!cacheKey) return undefined
    return () => {
      const items = virtualizer.takeSnapshot()
      if (items.length) snapshots.set(cacheKey, { ...shape.current, items })
    }
  }, [cacheKey, virtualizer])

  const rows = virtualizer.getVirtualItems()

  // The first row in view, past the sticky toolbar, as an item index. The
  // virtualizer's own range starts at the first row with any of it on screen,
  // which after a rail jump is the end of the run before, under the toolbar -
  // so the rail would light the letter above the one it jumped to.
  // A pixel of slack: measured heights are fractional and the scroll offset is
  // rounded, so a row ending exactly at the toolbar can poke a fraction past it.
  const below = (virtualizer.scrollOffset ?? 0) + STICKY_TOP + 1
  const firstRow = rows.find((row) => row.end > below)?.index ?? virtualizer.range?.startIndex ?? 0
  useEffect(() => {
    onFirstVisible?.(firstRow * columns, columns)
  }, [firstRow, columns, onFirstVisible])

  useEffect(() => {
    if (!handleRef) return undefined
    handleRef.current = {
      scrollToItem: (index) =>
        virtualizer.scrollToIndex(Math.floor(Math.max(0, index) / columns), { align: 'start' }),
    }
    return () => {
      handleRef.current = null
    }
  }, [handleRef, virtualizer, columns])

  // Measured through the virtualizer's own ref so each row reports its real
  // height: cards with square thumbnails grow with the column width, and titles
  // wrap to a second line at some widths and not others.
  const measureRef = useCallback(
    (node: HTMLDivElement | null) => virtualizer.measureElement(node),
    [virtualizer]
  )

  // A list to a screen reader. Only the rows near the viewport exist in the DOM,
  // so each item says where it sits in the whole collection (setsize/posinset):
  // "item 41 of 3,000" rather than a list that seems to hold a dozen.
  return (
    <div role="list" style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
      {rows.map((row) => {
        const start = row.index * columns
        const rowItems = items.slice(start, start + columns)
        return (
          <div
            key={row.key}
            role="none"
            data-index={row.index}
            ref={measureRef}
            style={{
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              // Rows are positioned from the top of the scroller, so the
              // container's own offset within it comes back out here.
              transform: `translateY(${row.start - virtualizer.options.scrollMargin}px)`,
              display: list ? 'flex' : 'grid',
              flexDirection: list ? 'column' : undefined,
              // Explicit tracks, not auto-fill: every row must use the same
              // column count the row assignment above used, including the
              // last one, which would otherwise stretch its few cards across
              // the full width.
              gridTemplateColumns: list ? undefined : `repeat(${columns}, minmax(0, 1fr))`,
              gap,
              paddingBottom: gap,
              boxSizing: 'border-box',
            }}
          >
            {rowItems.map((item, i) => {
              const index = start + i
              const node = renderItem(item, index, items)
              return (
                <div
                  {...itemProps?.(item)}
                  // The caller's own key (an item id) keeps a card's state when
                  // the list reorders; the index is only a fallback.
                  key={isValidElement(node) && node.key != null ? node.key : index}
                  role="listitem"
                  aria-setsize={setSize ?? items.length}
                  aria-posinset={indexOffset + index + 1}
                  // A grid, so the card inside stretches to the row's height as
                  // it did when it was the grid cell itself.
                  style={{ display: 'grid', minWidth: 0 }}
                >
                  {node}
                </div>
              )
            })}
          </div>
        )
      })}
    </div>
  )
}
