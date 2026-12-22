// A stand-in for @tanstack/react-virtual in view tests.
//
// jsdom lays nothing out, so the real virtualizer sees a zero-sized viewport
// and mounts no rows at all. A view test opts in with
//
//     vi.mock('@tanstack/react-virtual', () => import('../test/virtualizerMock'))
//
// and by default every row is mounted, as if the viewport were tall enough to
// show the whole list. A test of the windowing itself narrows it with
// `showRows`, and `scrollToIndex` (a rail jump) moves the window to the row it
// asked for, the way scrolling there would.
import { useReducer, useRef } from 'react'

interface Options {
  count: number
  estimateSize: (index: number) => number
}

// Shared with the component under test: which rows are "in view" (null: all),
// and every row a jump asked for.
let windowRows: number[] | null = null
export const scrolledTo: number[] = []
const listeners = new Set<() => void>()

/** Mount only `rows` from now on (null mounts them all again). */
export function showRows(rows: number[] | null): void {
  windowRows = rows
  for (const listener of listeners) listener()
}

/** Back to every row mounted, with no jumps recorded. Call in beforeEach. */
export function resetVirtualizer(): void {
  windowRows = null
  scrolledTo.length = 0
  listeners.clear()
}

/** The rows from `first` on, as many as `size`, as a window. */
export function rowsFrom(first: number, size = 3): number[] {
  return Array.from({ length: size }, (_, i) => first + i)
}

export function useVirtualizer({ count, estimateSize }: Options) {
  const [, rerender] = useReducer((n: number) => n + 1, 0)
  // One listener per mounted grid, kept for its lifetime.
  const listener = useRef<(() => void) | null>(null)
  if (!listener.current) {
    listener.current = rerender
    listeners.add(rerender)
  }
  const size = estimateSize(0)
  const rows = (windowRows ?? Array.from({ length: count }, (_, i) => i)).filter((i) => i < count)
  return {
    options: { scrollMargin: 0 },
    getTotalSize: () => count * size,
    getVirtualItems: () =>
      rows.map((index) => ({
        index,
        key: index,
        start: index * size,
        end: (index + 1) * size,
        size,
        lane: 0,
      })),
    range: { startIndex: rows[0] ?? 0, endIndex: rows.at(-1) ?? 0 },
    measure: () => {},
    measureElement: () => {},
    takeSnapshot: () => [],
    scrollToIndex: (row: number) => {
      scrolledTo.push(row)
      showRows(rowsFrom(row))
    },
  }
}
