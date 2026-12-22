import type { ReactNode } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom'
import useMediaGallery from './useMediaGallery'
import { SEARCH_DELAY } from './useDebouncedSearch'
import api from '../api'
import { MEDIA_CONFIGS } from '../components/media/mediaConfig'
import { fakeMediaGet } from '../test/fakeBrowseApi'

vi.mock('../api', () => ({
  default: { get: vi.fn() },
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
}))
vi.mock('../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false }),
}))

const mockGet = vi.mocked(api.get) as unknown as Mock<(url: string) => Promise<unknown>>

/** The search text of each round of folder counts asked for so far. */
const rounds = () =>
  mockGet.mock.calls
    .filter(([url]) => url.split('?')[0] === '/maps/groups')
    .map(([url]) => new URLSearchParams(url.split('?')[1]).get('q') ?? '')

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

/** The gallery, settled, at `url`. */
async function open(url = '/maps') {
  const view = renderHook(
    () => ({
      gallery: useMediaGallery(MEDIA_CONFIGS.map),
      navigate: useNavigate(),
      query: new URLSearchParams(useLocation().search),
    }),
    {
      wrapper: ({ children }: { children: ReactNode }) => (
        <MemoryRouter initialEntries={[url]}>{children}</MemoryRouter>
      ),
    }
  )
  await wait(0)
  mockGet.mockClear()
  const { result } = view
  return {
    ...view,
    box: () => result.current.gallery.filter,
    address: () => result.current.query.get('q'),
    /** Type `word` a letter at a time, as the box does. */
    type: async (word: string, gap = 80) => {
      for (let i = 1; i <= word.length; i++) {
        act(() => result.current.gallery.setFilter(word.slice(0, i)))
        expect(result.current.gallery.filter).toBe(word.slice(0, i))
        if (i < word.length) await wait(gap)
      }
    },
  }
}

describe('useMediaGallery search', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mockGet.mockReset()
    mockGet.mockImplementation(
      fakeMediaGet({
        listUrl: '/maps',
        collection: 'maps',
        foldersUrl: '/map-folders',
        items: [{ id: 'a', filename: 'dragon.png', relative_path: 'maps/Caves/dragon.png' }],
        folders: [],
        fallback: (url: string) =>
          Promise.resolve(url.startsWith('/saved-filters') ? { filters: [] } : {}),
      })
    )
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('asks once for a word typed at a normal speed', async () => {
    const { type, address } = await open()
    await type('dragon')
    expect(rounds()).toEqual([])
    expect(address()).toBeNull()
    await wait(SEARCH_DELAY)
    expect(rounds()).toEqual(['dragon'])
    expect(address()).toBe('dragon')
  })

  it('keeps every letter typed while a slow answer is on its way', async () => {
    const { type, box } = await open()
    const answer = mockGet.getMockImplementation()!
    mockGet.mockImplementation(
      (url) => new Promise((resolve) => setTimeout(() => resolve(answer(url)), 1000))
    )
    await type('dra')
    await wait(SEARCH_DELAY)
    await type('dragon', 150)
    await wait(1000)
    expect(box()).toBe('dragon')
    expect(rounds()).toEqual(['dra', 'dragon'])
  })

  it('applies at once on Enter, and only once', async () => {
    const { result, type } = await open()
    await type('dragon')
    act(() => result.current.gallery.applyFilter())
    await wait(0)
    expect(rounds()).toEqual(['dragon'])
    await wait(SEARCH_DELAY * 2)
    act(() => result.current.gallery.applyFilter())
    await wait(0)
    expect(rounds()).toEqual(['dragon'])
  })

  it('clears at once, dropping what was being typed', async () => {
    const { result, type, box, address } = await open('/maps?q=cave')
    await type('dragon')
    act(() => result.current.gallery.setFilter(''))
    await wait(0)
    expect(rounds()).toEqual([''])
    await wait(SEARCH_DELAY * 2)
    expect(rounds()).toEqual([''])
    expect(box()).toBe('')
    expect(address()).toBeNull()
  })

  it('takes a saved filter over what was being typed', async () => {
    const { result, type, box } = await open()
    await type('dragon')
    // A saved filter with no search of its own still means "no search".
    act(() =>
      result.current.gallery.setSortFilter({
        sort: 'size',
        order: 'desc',
        filters: { recent: true },
      })
    )
    await wait(SEARCH_DELAY * 2)
    expect(box()).toBe('')
    expect(rounds()).toEqual([''])
    expect(result.current.gallery.sortFilter).toMatchObject({ sort: 'size', order: 'desc' })
  })

  it('applies another filter at once, along with what was being typed', async () => {
    const { result, type, box } = await open()
    await type('dragon')
    act(() => result.current.gallery.toggleTag('night'))
    await wait(0)
    expect(rounds()).toEqual(['dragon'])
    // The sort bar builds its change from the state it was given.
    await type('dragons')
    const { sortFilter, setSortFilter } = result.current.gallery
    act(() => setSortFilter({ ...sortFilter, order: 'desc' }))
    await wait(SEARCH_DELAY * 2)
    expect(rounds()).toEqual(['dragon', 'dragons'])
    expect(box()).toBe('dragons')
    expect(result.current.gallery.sortFilter.order).toBe('desc')
  })

  it('follows a link or Back over what was being typed', async () => {
    const { result, type, box, address } = await open('/maps?q=cave')
    act(() => void result.current.navigate('/maps?q=tower'))
    await wait(0)
    expect(box()).toBe('tower')
    await type('dragon')
    act(() => void result.current.navigate(-1))
    await wait(SEARCH_DELAY * 2)
    expect(box()).toBe('cave')
    expect(address()).toBe('cave')
    expect(rounds()).toEqual(['tower', 'cave'])
  })

  it('asks for nothing after the page is left', async () => {
    const { type, unmount } = await open()
    await type('dragon')
    unmount()
    await wait(SEARCH_DELAY * 2)
    expect(rounds()).toEqual([])
  })
})
