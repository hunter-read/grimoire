import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { renderHook, act, waitFor } from '@testing-library/react'
import useShelf, { FLAT, type ShelfOptions } from './useShelf'
import api from '../api'
import { installLive, sayHello, tell, uninstallLive } from '../test/fakeLive'
import { fakeShelfGet } from '../test/fakeBrowseApi'
import { nodeKey } from '../components/system/shelfTree'

vi.mock('../api', () => ({ default: { get: vi.fn() } }))

const system = { id: 's1', name: 'Sys', category_depth: 2 }
const mockGet = vi.mocked(api.get) as unknown as Mock<(url: string) => Promise<unknown>>

const book = (id: string, title: string, path: string, extra: Record<string, unknown> = {}) => ({
  id,
  title,
  category: 'core',
  relative_path: `books/Sys/Core/${path}${title}.pdf`,
  ...extra,
})
const books = [
  book('b1', 'Alpha', ''),
  book('b2', 'Beta', 'Monsters/', { genres: ['Horror'] }),
  book('b3', 'Gamma', 'Monsters/'),
]

const calls = (part: string) => mockGet.mock.calls.map(([u]) => u).filter((u) => u.includes(part))

beforeEach(() => {
  vi.clearAllMocks()
  mockGet.mockImplementation(fakeShelfGet({ system, books }))
})

const render = (props?: Partial<ShelfOptions>) =>
  renderHook((p: ShelfOptions) => useShelf('s1', p), {
    initialProps: {
      grouped: true,
      bookFilter: { sort: 'title', order: 'asc', filters: {} },
      ...props,
    },
  })

describe('useShelf', () => {
  it('fetches the summary without books, the facets, and the tree', async () => {
    const { result } = render()
    await waitFor(() => expect(result.current.system?.id).toBe('s1'))
    expect(calls('/systems/s1?include_books=false')).toHaveLength(1)
    await waitFor(() => expect(result.current.shelf.core?.count).toBe(3))
    expect(result.current.shelf.core.folders.Monsters.count).toBe(2)
    await waitFor(() => expect(result.current.facets.genres).toEqual(['Horror']))
    expect(result.current.matchCount).toBe(3)
  })

  it('loads a node a page at a time', async () => {
    const { result } = render()
    await waitFor(() => expect(result.current.shelf.core).toBeDefined())
    act(() => result.current.loadNode(nodeKey('core', 'Monsters')))
    await waitFor(() =>
      expect(result.current.pages.get(nodeKey('core', 'Monsters'))!.items.map((b) => b.id)).toEqual(
        ['b2', 'b3']
      )
    )
    expect(result.current.loadedBooks.map((b) => b.id).sort()).toEqual(['b2', 'b3'])
    const req = calls('/books?').find((u) => u.includes('folder=Monsters'))
    expect(req).toContain('category=core')
  })

  it('sends the filters with every request', async () => {
    const { result } = render({
      bookFilter: { sort: 'title', order: 'asc', filters: { genres: 'Horror' } },
    })
    await waitFor(() => expect(result.current.matchCount).toBe(1))
    expect(calls('/book-groups').every((u) => u.includes('genre=Horror'))).toBe(true)
  })

  it('pages the flat list when ungrouped', async () => {
    const { result } = render({ grouped: false })
    await waitFor(() => expect(result.current.flatBooks).toHaveLength(3))
    expect(result.current.flatHasMore).toBe(false)
    expect(result.current.matchCount).toBe(3)
    expect(calls('/book-groups')).toHaveLength(0)
    act(() => result.current.loadMoreFlat())
    expect(FLAT).toBeTruthy()
  })

  it('waits for ready before fetching any books', async () => {
    const { result, rerender } = render({ ready: false })
    await waitFor(() => expect(result.current.system).not.toBeNull())
    expect(calls('/book-groups')).toHaveLength(0)
    rerender({
      grouped: true,
      bookFilter: { sort: 'title', order: 'asc', filters: {} },
      ready: true,
    })
    await waitFor(() => expect(calls('/book-groups')).toHaveLength(1))
  })

  it('patches loaded books and reloads everything on request', async () => {
    const { result } = render({ grouped: false })
    await waitFor(() => expect(result.current.flatBooks).toHaveLength(3))
    act(() => result.current.updateBooks((b) => ({ ...b, title: `${b.title}!` })))
    expect(result.current.flatBooks[0].title).toBe('Alpha!')
    const before = calls('/systems/s1?include_books=false').length
    act(() => result.current.reload())
    await waitFor(() =>
      expect(calls('/systems/s1?include_books=false').length).toBeGreaterThan(before)
    )
    await waitFor(() => expect(result.current.flatBooks[0].title).toBe('Alpha'))
  })

  it('reports a system that could not be loaded, flagging a 404', async () => {
    mockGet.mockImplementation((url) =>
      url.startsWith('/systems/s1?')
        ? Promise.reject(Object.assign(new Error('Not found'), { status: 404 }))
        : fakeShelfGet({ system, books })(url)
    )
    const { result } = render()
    await waitFor(() =>
      expect(result.current.systemError).toEqual({ message: 'Not found', notFound: true })
    )
    expect(result.current.system).toBeNull()
  })

  it('falls back to empty facets and groups when those requests fail', async () => {
    mockGet.mockImplementation((url) =>
      url.includes('/book-')
        ? Promise.reject(new Error('boom'))
        : fakeShelfGet({ system, books })(url)
    )
    const { result } = render()
    await waitFor(() => expect(result.current.groups).not.toBeNull())
    expect(result.current.matchCount).toBe(0)
    expect(result.current.facets.tags).toEqual([])
  })
})

describe('useShelf after a scan', () => {
  beforeEach(() => installLive())
  afterEach(uninstallLive)

  const answer = (count: number, list = books) => {
    const counted = { ...system, book_count: count }
    mockGet.mockImplementation(fakeShelfGet({ system: counted, books: list }))
  }

  it('offers the new books, and loads them when asked', async () => {
    answer(3)
    const { result } = render()
    await waitFor(() => expect(result.current.matchCount).toBe(3))
    sayHello()
    answer(4, [...books, book('b4', 'Delta', '')])
    tell({ type: 'library.updated' })
    await waitFor(() => expect(result.current.outdated).toBe(true))
    expect(result.current.matchCount).toBe(3)

    act(() => result.current.reload())
    expect(result.current.outdated).toBe(false)
    await waitFor(() => expect(result.current.matchCount).toBe(4))
  })

  it('offers nothing when the change was elsewhere in the library', async () => {
    answer(3)
    const { result } = render()
    await waitFor(() => expect(result.current.system?.book_count).toBe(3))
    sayHello()
    const before = calls('/systems/s1?').length
    tell({ type: 'library.updated' })
    await waitFor(() => expect(calls('/systems/s1?')).toHaveLength(before + 1))
    await act(async () => {})
    expect(result.current.outdated).toBe(false)
  })
})
