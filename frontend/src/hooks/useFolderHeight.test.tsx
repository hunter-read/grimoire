import { useRef } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import useFolderHeight from './useFolderHeight'

// An observer driven by hand: `report` says what the browser would.
class Observer {
  static made: Observer[] = []
  watched = new Set<Element>()
  constructor(private callback: ResizeObserverCallback) {
    Observer.made.push(this)
  }
  observe(el: Element) {
    this.watched.add(el)
  }
  unobserve(el: Element) {
    this.watched.delete(el)
  }
  disconnect() {}
}

const report = (heights: Record<string, number>, width = 900) => {
  const [observer] = Observer.made
  const entries = Object.entries(heights).map(([id, blockSize]) => ({
    target: screen.getByTestId(id),
    borderBoxSize: [{ blockSize, inlineSize: width }],
  }))
  observer['callback'](
    entries as unknown as ResizeObserverEntry[],
    observer as unknown as ResizeObserver
  )
}

function Row({ id, drawn, mode }: { id: string; drawn: boolean; mode: string }) {
  const ref = useRef<HTMLDivElement>(null)
  useFolderHeight(ref, drawn, mode)
  return <div ref={ref} data-testid={id} />
}

const List = ({ drawn, mode = 'browse' }: { drawn: string; mode?: string }) => (
  <div data-testid="list">
    {['a', 'b', 'c', 'd', 'e'].map((id) => (
      <Row key={id} id={id} drawn={drawn.includes(id)} mode={mode} />
    ))}
  </div>
)

const height = (id: string) =>
  screen.getByTestId(id).style.getPropertyValue('--folder-height') || null

describe('useFolderHeight', () => {
  beforeEach(() => {
    Observer.made = []
    vi.stubGlobal('ResizeObserver', Observer)
  })
  afterEach(() => void vi.unstubAllGlobals())

  it('gives the list the usual height of its drawn folders', () => {
    render(<List drawn="abc" />)
    expect(Observer.made).toHaveLength(1)
    expect([...Observer.made[0].watched]).toHaveLength(3)
    report({ a: 78, b: 78, c: 107 })
    expect(height('list')).toBe('78px')
    expect(height('c')).toBe('107px')
    expect(height('d')).toBeNull()
  })

  it('keeps the height of a folder drawn before, and the usual one, as others are drawn', () => {
    const { rerender } = render(<List drawn="abc" />)
    report({ a: 78, b: 78, c: 107 })
    rerender(<List drawn="de" />)
    report({ d: 107, e: 107 })
    expect(height('list')).toBe('78px')
    expect(height('c')).toBe('107px')
  })

  it('follows a change to most of the drawn folders, not to one of them', () => {
    render(<List drawn="abc" />)
    report({ a: 74, b: 74, c: 74 })
    report({ a: 100 })
    expect(height('list')).toBe('74px')
    report({ b: 78, c: 78 })
    expect(height('list')).toBe('78px')
  })

  it('starts over when the list is another width', () => {
    const { rerender } = render(<List drawn="abc" />)
    report({ a: 78, b: 78, c: 107 })
    rerender(<List drawn="ab" />)
    report({ a: 107, b: 107 }, 600)
    expect(height('list')).toBe('107px')
    expect(height('c')).toBeNull()
  })

  it('starts over when folders are drawn another way', () => {
    const { rerender } = render(<List drawn="abc" />)
    report({ a: 78, b: 78, c: 107 })
    rerender(<List drawn="ab" mode="select" />)
    expect(height('c')).toBeNull()
    report({ a: 51, b: 51 })
    expect(height('list')).toBe('51px')
  })

  it('does not take one odd folder for the usual', () => {
    const { rerender } = render(<List drawn="a" />)
    report({ a: 107 })
    report({ a: 160 })
    expect(height('list')).toBe('107px')
    rerender(<List drawn="abcd" />)
    report({ b: 78, c: 78, d: 78 })
    expect(height('list')).toBe('78px')
  })

  it.each([
    ['scrolls by the difference where the browser would let the page move', false, 29],
    ['leaves it to a browser that keeps the page in place', true, 0],
  ])('%s', (_name, supported, moved) => {
    vi.stubGlobal('CSS', { supports: () => supported })
    const scrollBy = vi.spyOn(window, 'scrollBy').mockImplementation(() => {})
    const { rerender } = render(<List drawn="cde" />)
    report({ c: 78, d: 78, e: 78 })
    // Only `a` and `b` are above the top of the view.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element
    ) {
      return { top: 'ab'.includes(this.getAttribute('data-testid')!) ? -500 : 0 } as DOMRect
    })
    rerender(<List drawn="abcde" />)
    report({ a: 107, b: 78 })
    const total = scrollBy.mock.calls.reduce(
      (sum, [to]) => sum + ((to as ScrollToOptions).top ?? 0),
      0
    )
    expect(total).toBe(moved)
    // Drawn again at the height it was held at: nothing to make up for.
    scrollBy.mockClear()
    rerender(<List drawn="cde" />)
    rerender(<List drawn="acde" />)
    report({ a: 107 })
    expect(scrollBy).not.toHaveBeenCalled()
    vi.restoreAllMocks()
  })

  it('ignores a report for a folder no longer drawn, and does without an observer', () => {
    const { rerender } = render(<List drawn="ab" />)
    rerender(<List drawn="b" />)
    report({ a: 20 })
    expect(height('list')).toBeNull()
    vi.stubGlobal('ResizeObserver', undefined)
    rerender(<List drawn="abc" />)
    expect(height('list')).toBeNull()
  })
})
