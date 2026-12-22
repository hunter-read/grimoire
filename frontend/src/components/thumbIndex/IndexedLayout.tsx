import { useMemo, useRef } from 'react'
import type { ReactNode } from 'react'
import ThumbIndex from './ThumbIndex'
import useScrollSpy from '../../hooks/useScrollSpy'
import jumpToSection from '../../utils/jumpToSection'
import { buildRuns, sectionId, type IndexRun, type RailTab } from '../../utils/thumbIndex'

// A list shorter than this, or with fewer runs, reads fine without an index: it
// gets no rail.
export const MIN_INDEXED_ITEMS = 30
const MIN_RUNS = 3

/** What the first row of a run carries, so the rail can find and link to it. */
export interface IndexAnchor {
  id: string
  'data-index-key': string
}

/** A row's anchor props when it starts a run, otherwise undefined. */
export type AnchorOf<T> = (item: T) => IndexAnchor | undefined

export interface IndexedLayoutProps<T> {
  /** The rows, already in display order. */
  items: readonly T[]
  /** A row's run key: its letter, decade, or month. */
  keyOf: (item: T) => string
  /** A row's name, for the rail's preview. */
  nameOf: (item: T) => string
  /** What a row holds (the maps in a folder), when the rail should total it. */
  unitsOf?: (item: T) => number
  /** Index this list at all (the sort has landmarks to jump between). */
  enabled: boolean
  /** Prefix for the anchor ids. */
  scope: string
  /** The rail's landmark name: "Jump to systems by letter". */
  railLabel: string
  /** What a tab holds: "9 folders · 1,012 maps". */
  describe: (run: Pick<RailTab, 'count' | 'units'>) => string
  /** A run's label as shown (a decade, a month). */
  formatLabel?: (label: string) => string
  /**
   * Renders every row as one list. Spread `anchorOf(item)` onto each row's
   * outermost element: the first row of each run gets the props the rail jumps
   * to, every other row gets nothing.
   */
  renderItems: (items: T[], anchorOf: AnchorOf<T>) => ReactNode
  /** Changes when the rows move without a scroll (a folder opened). */
  version?: unknown
  /**
   * For a windowed list (see `onJumpTo`): the index of the last item on the
   * first row in view. Every run starting at or before it has had its first
   * row scrolled past the toolbar, so the last of them is the current one -
   * worked out here because the anchors of rows off screen are not in the DOM
   * to be read. On a grid a run can start part-way along a row, which is why
   * this is the row's last item rather than its first.
   */
  reached?: number
  /**
   * Makes the list windowed: only the rows near the viewport are mounted, so a
   * jump cannot look its row up in the DOM. Called instead with the index of
   * the run's first row, to scroll there and focus it.
   */
  onJumpTo?: (index: number) => void
}

const noAnchor = () => undefined

/**
 * A long list with the thumb index beside it.
 *
 * The list stays one continuous run of rows - no letter headings breaking it
 * up. The first row of each run (a letter, decade or month) is marked with
 * `data-index-key`, which is what the rail's tabs jump to and the scroll spy
 * reads to light up the current letter. A short list, or one whose sort has no
 * landmarks (size, page count), renders with no rail.
 */
export default function IndexedLayout<T>({
  items,
  keyOf,
  nameOf,
  unitsOf,
  enabled,
  scope,
  railLabel,
  describe,
  formatLabel = (l) => l,
  renderItems,
  version,
  reached = 0,
  onJumpTo,
}: IndexedLayoutProps<T>) {
  const windowed = onJumpTo !== undefined
  const listRef = useRef<HTMLDivElement>(null)
  const runs: IndexRun<T>[] = useMemo(
    () => (enabled ? buildRuns(items, keyOf, { nameOf, unitsOf }) : []),
    // The accessor functions are inline at every call site; the rows and the
    // switch are what change the runs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [items, enabled]
  )
  const indexed = enabled && items.length >= MIN_INDEXED_ITEMS && runs.length >= MIN_RUNS
  const anchors = useMemo(() => {
    const map = new Map<T, IndexAnchor>()
    for (const run of runs) {
      map.set(run.items[0], { id: sectionId(scope, run.key), 'data-index-key': run.key })
    }
    return map
  }, [runs, scope])
  // Where each run starts in the list, for a windowed list's jumps and spy.
  const starts = useMemo(() => {
    const map = new Map<string, number>()
    let at = 0
    for (const run of runs) {
      map.set(run.key, at)
      at += run.count
    }
    return map
  }, [runs])
  // The runs as a stable string: callers rebuild their sorted rows on every
  // render, and the scroll listener should not be re-attached for that.
  const shape = runs.map((r) => `${r.key}:${r.count}`).join('|')
  const spied = useScrollSpy(listRef, indexed && !windowed, version ?? shape)
  const current = useMemo(() => {
    if (!windowed) return spied
    let key: string | null = null
    for (const [run, start] of starts) {
      if (start > reached) break
      key = run
    }
    return key
  }, [windowed, spied, starts, reached])

  if (!indexed) return <>{renderItems([...items], noAnchor)}</>

  return (
    <div className="indexed-layout">
      <div ref={listRef} className="indexed-layout__list">
        {renderItems([...items], (item) => anchors.get(item))}
      </div>
      <ThumbIndex
        entries={runs}
        current={current}
        onJump={(tab) =>
          windowed ? onJumpTo(starts.get(tab.key) ?? 0) : jumpToSection(listRef.current, tab.key)
        }
        label={railLabel}
        describe={describe}
        formatLabel={formatLabel}
        scope={scope}
      />
    </div>
  )
}
