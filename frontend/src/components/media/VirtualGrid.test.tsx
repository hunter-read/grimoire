import { describe, it, expect, beforeEach, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import VirtualGrid from './VirtualGrid'
import { clearRowSnapshots, columnsFor, type VirtualGridHandle } from './VirtualGridRows'
import type { ReactElement } from 'react'

interface VirtualizerOpts {
  count: number
  getScrollElement: () => Element | null
  initialOffset?: number | (() => number)
  estimateSize: (index: number) => number
  initialMeasurementsCache?: unknown[]
}
interface Item {
  id: string
  name: string
}

// jsdom reports every element as zero-sized and never scrolls, so the real
// virtualizer would render no rows. These tests cover the parts that do not
// need layout: the column arithmetic, the row assignment it drives, and that
// only the rows the virtualizer asks for are rendered.
let virtualRows: number[]
// Every scroll element the virtualizer was constructed with, in order. A null
// in here is the bug: see the scroll-jump test below.
let scrollElementsSeen: (Element | null)[] = []
// What the virtualizer was told its starting offset is. 0 while the page is
// scrolled elsewhere means it will yank the page to the top on attach.
let initialOffsetsSeen: (number | undefined)[] = []
// Rows the grid was asked to scroll to.
const scrolledTo: number[] = []
// Every virtualizer's options, in order.
let optionsSeen: VirtualizerOpts[] = []
// What the next grid to unmount reports it measured.
let snapshot: unknown[] = []
// How many times a grid threw its measured heights away.
let measures = 0
// Where the scroller is, in the virtualizer's terms.
let scrollOffset = 0

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: (opts: VirtualizerOpts) => {
    optionsSeen.push(opts)
    scrollElementsSeen.push(opts.getScrollElement())
    initialOffsetsSeen.push(
      typeof opts.initialOffset === 'function' ? opts.initialOffset() : opts.initialOffset
    )
    return {
      options: { scrollMargin: 0 },
      getTotalSize: () => virtualRows.length * 240,
      getVirtualItems: () =>
        virtualRows
          .filter((i) => i < opts.count)
          .map((index) => ({ index, key: index, start: index * 240, end: (index + 1) * 240 })),
      measure: () => {
        measures += 1
      },
      measureElement: () => {},
      takeSnapshot: () => snapshot,
      range: { startIndex: virtualRows[0] ?? 0, endIndex: virtualRows.at(-1) ?? 0 },
      scrollOffset,
      scrollToIndex: (row: number) => scrolledTo.push(row),
    }
  },
}))

beforeEach(() => {
  virtualRows = [0, 1, 2]
  scrolledTo.length = 0
  scrollElementsSeen = []
  initialOffsetsSeen = []
  optionsSeen = []
  snapshot = []
  measures = 0
  scrollOffset = 0
  clearRowSnapshots()
  globalThis.ResizeObserver = class {
    observe() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

const items = (n: number): Item[] =>
  Array.from({ length: n }, (_, i) => ({ id: `i${i}`, name: `item ${i}` }))
const renderItem = (item: Item) => <span key={item.id} data-testid="cell" />

describe('columnsFor', () => {
  it('fits as many whole tracks as the width allows, counting gutters between them', () => {
    // 1320 wide, 130px tracks, 12px gutters: 9 tracks need 9*130 + 8*12 = 1266.
    expect(columnsFor(1320, 130, 12)).toBe(9)
    // A tenth track would need 1408.
    expect(columnsFor(1407, 130, 12)).toBe(9)
    expect(columnsFor(1408, 130, 12)).toBe(10)
  })

  it('never reports fewer than one column', () => {
    expect(columnsFor(50, 200, 16)).toBe(1)
    expect(columnsFor(0, 200, 16)).toBe(1)
  })

  it('falls back to one column when the width is not known yet', () => {
    // Before the first measurement there is no width to divide.
    expect(columnsFor(undefined, 130, 12)).toBe(1)
  })
})

describe('VirtualGrid', () => {
  it('is a list whose items say where they sit in the whole collection', () => {
    // Only the visible rows exist, so each item carries its position and the
    // full count for a screen reader.
    virtualRows = [1]
    render(<VirtualGrid items={items(3)} renderItem={renderItem} minColumn={130} gap={12} />)
    expect(screen.getByRole('list')).toBeInTheDocument()
    const [item] = screen.getAllByRole('listitem')
    expect(item).toHaveAttribute('aria-setsize', '3')
    expect(item).toHaveAttribute('aria-posinset', '2')
  })

  it('falls back to the index for an item rendered without a key', () => {
    virtualRows = [0]
    render(
      <VirtualGrid items={items(1)} renderItem={() => 'plain text'} minColumn={130} gap={12} />
    )
    expect(screen.getByRole('listitem')).toHaveTextContent('plain text')
  })

  it('renders only the rows the virtualizer asks for', () => {
    virtualRows = [0]
    render(<VirtualGrid items={items(100)} renderItem={renderItem} minColumn={130} gap={12} />)
    // One row, and with no measured width that row holds a single column.
    expect(screen.getAllByTestId('cell')).toHaveLength(1)
  })

  it('reserves the full scroll height even though most rows are unmounted', () => {
    virtualRows = [0]
    const { container } = render(
      <VirtualGrid items={items(100)} renderItem={renderItem} minColumn={130} gap={12} />
    )
    // The spacer carries the whole list's height so the scrollbar is honest.
    const spacer = container.firstChild!.firstChild as HTMLElement
    expect(spacer.style.height).toBe('240px')
    expect(spacer.style.position).toBe('relative')
  })

  it('gives every row the same explicit column count', () => {
    // auto-fill would stretch a short final row across the full width; explicit
    // tracks keep the last row's cards the same size as every other row's.
    virtualRows = [0, 1]
    const { container } = render(
      <VirtualGrid items={items(3)} renderItem={renderItem} minColumn={130} gap={12} />
    )
    const rows = [...container.querySelectorAll<HTMLElement>('[data-index]')]
    expect(rows).toHaveLength(2)
    for (const row of rows) {
      expect(row.style.gridTemplateColumns).toBe('repeat(1, minmax(0px, 1fr))')
    }
  })

  it('stacks one item per row in list mode', () => {
    virtualRows = [0, 1]
    const { container } = render(
      <VirtualGrid items={items(2)} renderItem={renderItem} minColumn={130} gap={8} list />
    )
    const rows = [...container.querySelectorAll<HTMLElement>('[data-index]')]
    expect(rows).toHaveLength(2)
    // List rows are flex columns, not grids.
    expect(rows[0].style.display).toBe('flex')
    expect(rows[0].style.gridTemplateColumns).toBe('')
  })

  it('asks for no rows when there are no items', () => {
    render(<VirtualGrid items={[]} renderItem={renderItem} minColumn={130} gap={12} />)
    expect(screen.queryByTestId('cell')).not.toBeInTheDocument()
  })
})

describe('scroll offset seeding (issue #531: expanding a folder jumped to the top)', () => {
  // A scrollable ancestor, the way <main> is in AppShell.
  const inScroller = (ui: ReactElement) => render(<div style={{ overflowY: 'auto' }}>{ui}</div>)

  it('seeds the virtualizer with the live scroll position of the page', () => {
    // The regression. A virtualizer attaches to its scroll element on the first
    // _willUpdate and immediately re-applies the offset it believes it is at.
    // That comes from getScrollOffset(), which seeds from options.initialOffset
    // and defaults to 0 - so every grid that mounted asked the page to scroll
    // to the top. Expanding a folder mounts a grid; collapsing only unmounts
    // one, which is why the jump was one-way.
    const scroller = document.createElement('div')
    scroller.style.overflowY = 'auto'
    document.body.appendChild(scroller)
    Object.defineProperty(scroller, 'scrollTop', { value: 500, writable: true, configurable: true })

    render(<VirtualGrid items={items(6)} renderItem={renderItem} minColumn={130} />, {
      container: scroller,
    })

    expect(initialOffsetsSeen.at(-1)).toBe(500)
  })

  it('does not create the virtualizer before the scroll element is resolved', () => {
    // The virtualizer reads initialOffset on its first render (through
    // calculateRange) and caches it. Created too early it caches 0, then
    // re-applies that 0 on attach - a scrollTo({top: 0}) on the whole page.
    const scroller = document.createElement('div')
    scroller.style.overflowY = 'auto'
    document.body.appendChild(scroller)
    Object.defineProperty(scroller, 'scrollTop', { value: 500, writable: true, configurable: true })

    render(<VirtualGrid items={items(6)} renderItem={renderItem} minColumn={130} />, {
      container: scroller,
    })

    // Every construction saw a real offset; none saw the premature 0.
    expect(initialOffsetsSeen.length).toBeGreaterThan(0)
    expect(initialOffsetsSeen).not.toContain(0)
  })

  it('falls back to 0 when there is no scrolling ancestor', () => {
    // A page whose document scrolls has none. Seeding must not throw there, and
    // 0 is the honest answer rather than a guess.
    render(<VirtualGrid items={items(6)} renderItem={renderItem} minColumn={130} />)
    expect(initialOffsetsSeen.at(-1)).toBe(0)
  })

  it('still renders its rows', () => {
    inScroller(<VirtualGrid items={items(6)} renderItem={renderItem} minColumn={130} />)
    expect(screen.getAllByTestId('cell').length).toBeGreaterThan(0)
  })

  it('numbers items from where a list opened part-way starts', () => {
    virtualRows = [0]
    render(
      <VirtualGrid
        items={items(2)}
        renderItem={renderItem}
        minColumn={130}
        gap={12}
        list
        indexOffset={500}
        setSize={9000}
      />
    )
    const [first] = screen.getAllByRole('listitem')
    expect(first).toHaveAttribute('aria-posinset', '501')
    expect(first).toHaveAttribute('aria-setsize', '9000')
  })

  it('reports the first item in view and scrolls to an item on request', () => {
    virtualRows = [2, 3]
    const onFirstVisible = vi.fn()
    const handleRef = { current: null as VirtualGridHandle | null }
    const { unmount } = render(
      <VirtualGrid
        items={items(6)}
        renderItem={renderItem}
        minColumn={130}
        gap={12}
        list
        onFirstVisible={onFirstVisible}
        handleRef={handleRef}
      />
    )
    expect(onFirstVisible).toHaveBeenLastCalledWith(2, 1)
    handleRef.current!.scrollToItem(4)
    expect(scrolledTo).toEqual([4])
    unmount()
    expect(handleRef.current).toBeNull()
  })
})

describe('row heights', () => {
  // jsdom has no layout, so the container's width is stubbed where it matters.
  const withWidth = (width: number) =>
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(width)

  it('estimates unmeasured rows from the caller, plus the gap between rows', () => {
    const width = withWidth(472)
    render(
      <VirtualGrid
        items={items(9)}
        renderItem={renderItem}
        minColumn={150}
        gap={11}
        estimateRowHeight={(columnWidth) => columnWidth * 2}
      />
    )
    // 472px holds three 150px columns and two 11px gutters: each 150 wide.
    expect(optionsSeen.at(-1)!.estimateSize(0)).toBe(311)
    width.mockRestore()
  })

  it('falls back to a fixed estimate with no width to go on', () => {
    render(
      <VirtualGrid
        items={items(3)}
        renderItem={renderItem}
        minColumn={150}
        estimateRowHeight={() => 99}
      />
    )
    expect(optionsSeen.at(-1)!.estimateSize(0)).toBe(240)
  })

  it('starts with the real column count, and keeps measurements until it changes', () => {
    const width = withWidth(472)
    render(<VirtualGrid items={items(9)} renderItem={renderItem} minColumn={150} gap={11} />)
    // Three rows of three from the first render, not nine rows of one.
    expect(optionsSeen.map((o) => o.count)).not.toContain(9)
    expect(measures).toBe(0)
    width.mockRestore()
  })

  it('gives a grid mounted again the heights it measured before', () => {
    const width = withWidth(472)
    const grid = (n: number) => (
      <VirtualGrid items={items(n)} renderItem={renderItem} minColumn={150} gap={11} cacheKey="k" />
    )
    snapshot = [{ index: 0, key: 0, start: 0, end: 333, size: 333, lane: 0 }]
    render(grid(9)).unmount()
    // Back with the same rows: the measured heights come with it.
    render(grid(9))
    expect(optionsSeen.at(-1)!.initialMeasurementsCache).toEqual(snapshot)
    width.mockRestore()
  })

  it('starts afresh when the rows are not the ones measured', () => {
    const width = withWidth(472)
    const grid = (n: number) => (
      <VirtualGrid items={items(n)} renderItem={renderItem} minColumn={150} gap={11} cacheKey="k" />
    )
    snapshot = [{ index: 0, key: 0, start: 0, end: 333, size: 333, lane: 0 }]
    render(grid(9)).unmount()
    // A filter left a different number of rows: row 0 is not the row it was.
    render(grid(30))
    expect(optionsSeen.at(-1)!.initialMeasurementsCache).toEqual([])
    width.mockRestore()
  })

  it('puts the caller attributes on each item', () => {
    virtualRows = [0]
    render(
      <VirtualGrid
        items={items(2)}
        renderItem={renderItem}
        minColumn={130}
        list
        itemProps={(item) => (item.id === 'i0' ? { id: 'first' } : undefined)}
      />
    )
    expect(screen.getByRole('listitem')).toHaveAttribute('id', 'first')
  })
})

describe('the first item in view', () => {
  it('skips a row left under the sticky toolbar', () => {
    // Rows are 240px. Scrolled to 400, row 1 (240-480) shows only its last
    // 80px - the strip the toolbar covers - so row 2 is the first seen. So too
    // a pixel short of that, where rounding leaves a sliver of row 1 showing.
    virtualRows = [1, 2, 3]
    scrollOffset = 399
    const onFirstVisible = vi.fn()
    render(
      <VirtualGrid
        items={items(6)}
        renderItem={renderItem}
        minColumn={130}
        list
        onFirstVisible={onFirstVisible}
      />
    )
    expect(onFirstVisible).toHaveBeenLastCalledWith(2, 1)
  })

  it('counts a row that reaches below the toolbar', () => {
    virtualRows = [1, 2, 3]
    scrollOffset = 398
    const onFirstVisible = vi.fn()
    render(
      <VirtualGrid
        items={items(6)}
        renderItem={renderItem}
        minColumn={130}
        list
        onFirstVisible={onFirstVisible}
      />
    )
    expect(onFirstVisible).toHaveBeenLastCalledWith(1, 1)
  })

  it('works its rows out again when something above it moves it', () => {
    let resized = () => {}
    const watched: Element[] = []
    globalThis.ResizeObserver = class {
      constructor(callback: () => void) {
        resized = callback
      }
      observe(el: Element) {
        watched.push(el)
      }
      disconnect() {}
    } as unknown as typeof ResizeObserver
    let top = 0
    const offset = vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(() => top)
    render(
      <div style={{ overflowY: 'auto' }}>
        <section>
          <VirtualGrid items={items(3)} renderItem={renderItem} minColumn={130} />
        </section>
      </div>
    )
    // The boxes it shares with what is above it, up to the one that scrolls.
    expect(watched).toContain(document.querySelector('section'))
    expect(watched).not.toContain(document.querySelector('div[style*="overflow"]'))
    const before = optionsSeen.length
    act(() => resized())
    expect(optionsSeen).toHaveLength(before)
    top = 400
    act(() => resized())
    expect(optionsSeen.at(-1)).toMatchObject({ scrollMargin: 400 })
    offset.mockRestore()
  })
})
