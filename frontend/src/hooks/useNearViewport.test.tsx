import { useRef } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import useNearViewport from './useNearViewport'

// An observer driven by hand, which reports nothing until told to.
class Observer {
  static made: Observer[] = []
  watched = new Set<Element>()
  disconnected = false
  constructor(
    private callback: IntersectionObserverCallback,
    public options: IntersectionObserverInit
  ) {
    Observer.made.push(this)
  }
  observe(el: Element) {
    this.watched.add(el)
  }
  unobserve(el: Element) {
    this.watched.delete(el)
  }
  disconnect() {
    this.disconnected = true
  }
  report(target: Element, isIntersecting: boolean) {
    this.callback(
      [{ target, isIntersecting } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver
    )
  }
}

function Row({ name }: { name: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const near = useNearViewport(ref)
  return (
    <div ref={ref} data-testid={name}>
      <button>{near ? 'near' : 'far'}</button>
    </div>
  )
}

const List = ({ names }: { names: string[] }) => (
  <div data-testid="scroller" style={{ overflowY: 'auto' }}>
    <div>
      {names.map((n) => (
        <Row key={n} name={n} />
      ))}
    </div>
  </div>
)

// Where each row sits, by test id; the scroller is 600px tall.
const tops: Record<string, number> = { a: 0, b: 1390, c: 1500, above: -2000 }

describe('useNearViewport', () => {
  beforeEach(() => {
    Observer.made = []
    vi.stubGlobal('IntersectionObserver', Observer)
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element
    ) {
      const id = this.getAttribute('data-testid') ?? ''
      const [top, height] = id === 'scroller' ? [0, 600] : [tops[id] ?? 0, 76]
      return { top, bottom: top + height } as DOMRect
    })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('knows which rows are near before anything is reported', () => {
    render(<List names={['above', 'a', 'b', 'c']} />)
    const said = ['above', 'a', 'b', 'c'].map((n) => screen.getByTestId(n).textContent)
    expect(said).toEqual(['far', 'near', 'near', 'far'])
  })

  it('watches a list with one observer, on the element that scrolls', () => {
    const { rerender, unmount } = render(<List names={['a', 'b', 'c']} />)
    expect(Observer.made).toHaveLength(1)
    const [observer] = Observer.made
    expect(observer.options.root).toBe(screen.getByTestId('scroller'))
    rerender(<List names={['a', 'c']} />)
    expect(observer.watched.size).toBe(2)
    expect(observer.disconnected).toBe(false)
    unmount()
    expect(observer.disconnected).toBe(true)
  })

  it('follows a row in and out of view', () => {
    render(<List names={['a', 'c']} />)
    const row = screen.getByTestId('c')
    act(() => Observer.made[0].report(row, true))
    expect(row).toHaveTextContent('near')
    act(() => Observer.made[0].report(row, false))
    expect(row).toHaveTextContent('far')
  })

  it('keeps a row that holds the focus', () => {
    render(<List names={['a']} />)
    const row = screen.getByTestId('a')
    row.querySelector('button')!.focus()
    act(() => Observer.made[0].report(row, false))
    expect(row).toHaveTextContent('near')
  })

  it('counts every row as near where nothing can be observed', () => {
    vi.stubGlobal('IntersectionObserver', undefined)
    render(<List names={['c']} />)
    expect(screen.getByTestId('c')).toHaveTextContent('near')
  })
})
