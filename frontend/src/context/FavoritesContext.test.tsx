import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'
import { FOCUS_RELOAD_INTERVAL_MS, FavoritesProvider, useFavorites } from './FavoritesContext'
import api from '../api'

vi.mock('../api', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), patch: vi.fn() },
}))

const mockGet = vi.mocked(api.get) as unknown as Mock
const mockPost = vi.mocked(api.post) as unknown as Mock
const mockDelete = vi.mocked(api.delete) as unknown as Mock

function FavDisplay({ type, id }: { type: string; id: string }) {
  const { isFavorite, toggleFavorite, items } = useFavorites()
  return (
    <div>
      <span data-testid="is-fav">{isFavorite(type, id) ? 'yes' : 'no'}</span>
      <span data-testid="count">{items.length}</span>
      <button onClick={() => toggleFavorite(type, id)}>Toggle</button>
    </div>
  )
}

function renderFavorites(type = 'book', id = 'b1') {
  return render(
    <FavoritesProvider>
      <FavDisplay type={type} id={id} />
    </FavoritesProvider>
  )
}

describe('FavoritesContext', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('loads favorites on mount', async () => {
    mockGet.mockResolvedValue({
      favorites: [{ item_type: 'book', item_id: 'b1' }],
      items: [{ item_type: 'book', item_id: 'b1', title: 'PHB' }],
    })

    renderFavorites('book', 'b1')

    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('yes'))
    expect(screen.getByTestId('count').textContent).toBe('1')
  })

  it('isFavorite returns false for items not in the list', async () => {
    mockGet.mockResolvedValue({ favorites: [], items: [] })

    renderFavorites('book', 'unknown')

    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/favorites'))
    expect(screen.getByTestId('is-fav').textContent).toBe('no')
  })

  it('toggleFavorite calls POST and adds to local state when not yet favorited', async () => {
    // First call: initial load. Second call: reload after add.
    mockGet.mockResolvedValueOnce({ favorites: [], items: [] }).mockResolvedValueOnce({
      favorites: [{ item_type: 'book', item_id: 'b2' }],
      items: [],
    })
    mockPost.mockResolvedValue({ item_type: 'book', item_id: 'b2' })

    renderFavorites('book', 'b2')
    await waitFor(() => expect(api.get).toHaveBeenCalled())

    await act(() => screen.getByText('Toggle').click())

    expect(api.post).toHaveBeenCalledWith('/favorites', { item_type: 'book', item_id: 'b2' })
    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('yes'))
    // Refetched for the new item's details, though the list was seconds old.
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2))
  })

  it('toggleFavorite calls DELETE and removes from local state when already favorited', async () => {
    mockGet.mockResolvedValue({
      favorites: [{ item_type: 'book', item_id: 'b3' }],
      items: [{ item_type: 'book', item_id: 'b3', title: 'DMG' }],
    })
    mockDelete.mockResolvedValue(null)

    renderFavorites('book', 'b3')
    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('yes'))

    await act(() => screen.getByText('Toggle').click())

    expect(api.delete).toHaveBeenCalledWith('/favorites/book/b3')
    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('no'))
  })

  it('removes the item from the items list when unfavorited', async () => {
    mockGet.mockResolvedValue({
      favorites: [{ item_type: 'map', item_id: 'm1' }],
      items: [{ item_type: 'map', item_id: 'm1', filename: 'dungeon.png' }],
    })
    mockDelete.mockResolvedValue(null)

    renderFavorites('map', 'm1')
    await waitFor(() => expect(screen.getByTestId('count').textContent).toBe('1'))

    await act(() => screen.getByText('Toggle').click())

    await waitFor(() => expect(screen.getByTestId('count').textContent).toBe('0'))
  })

  it('hands consumers the same value while the favorites are unchanged', async () => {
    mockGet.mockResolvedValue({ favorites: [], items: [] })
    const seen: unknown[] = []
    function Capture() {
      seen.push(useFavorites())
      return null
    }
    const tree = () => (
      <FavoritesProvider>
        <Capture />
      </FavoritesProvider>
    )
    const { rerender } = render(tree())
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/favorites'))
    await act(async () => {})
    const before = seen[seen.length - 1]
    rerender(tree())
    expect(seen[seen.length - 1]).toBe(before)
  })
})

describe('FavoritesContext - returning to the tab', () => {
  let now = 1_000_000
  const LIST = { favorites: [{ item_type: 'book', item_id: 'b1' }], items: [] }

  // Hide the tab, then show it again, as switching away and back does.
  const switchBack = () =>
    act(() => {
      for (const state of ['hidden', 'visible']) {
        Object.defineProperty(document, 'visibilityState', { value: state, configurable: true })
        document.dispatchEvent(new Event('visibilitychange'))
      }
    })

  function ReloadButton() {
    const { reload } = useFavorites()
    return <button onClick={reload}>Reload</button>
  }

  const mount = () =>
    render(
      <FavoritesProvider>
        <FavDisplay type="book" id="b1" />
        <ReloadButton />
      </FavoritesProvider>
    )

  beforeEach(() => {
    vi.resetAllMocks()
    now = 1_000_000
    vi.spyOn(Date, 'now').mockImplementation(() => now)
  })

  afterEach(() => {
    vi.restoreAllMocks()
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
  })

  it('sends at most one request for many switches within the interval', async () => {
    mockGet.mockResolvedValue(LIST)
    mount()
    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('yes'))
    for (let i = 0; i < 5; i++) {
      now += 10_000
      switchBack()
    }
    // Only the load on mount: every switch came back within a minute of it.
    expect(mockGet).toHaveBeenCalledTimes(1)
  })

  it('fetches again once the list is older than the interval', async () => {
    mockGet.mockResolvedValueOnce({ favorites: [], items: [] }).mockResolvedValue(LIST)
    mount()
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(1))
    // A favorite added in another tab shows once the interval has passed.
    now += FOCUS_RELOAD_INTERVAL_MS
    switchBack()
    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('yes'))
    expect(mockGet).toHaveBeenCalledTimes(2)
  })

  it('always fetches on an explicit reload', async () => {
    mockGet.mockResolvedValue(LIST)
    mount()
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(1))
    act(() => screen.getByRole('button', { name: 'Reload' }).click())
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2))
  })

  it('tries again on the next return after a failed fetch', async () => {
    mockGet.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(LIST)
    mount()
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(1))
    // Give the failure time to settle; the list never arrived, so it is not fresh.
    await act(async () => {})
    now += 1_000
    switchBack()
    await waitFor(() => expect(screen.getByTestId('is-fav').textContent).toBe('yes'))
  })

  it('still counts a fetch under way when an overlapping one finishes first', async () => {
    // The load on mount hangs; an explicit reload overlaps it and fails.
    let failSecond!: (reason: unknown) => void
    mockGet
      .mockReturnValueOnce(new Promise(() => {}))
      .mockReturnValueOnce(new Promise((_, reject) => (failSecond = reject)))
      .mockResolvedValue(LIST)
    mount()
    act(() => screen.getByRole('button', { name: 'Reload' }).click())
    await act(async () => failSecond(new Error('offline')))
    // The first is still running, so a return to the tab does not add a third.
    now += FOCUS_RELOAD_INTERVAL_MS * 2
    switchBack()
    expect(mockGet).toHaveBeenCalledTimes(2)
  })

  it('does not start a second fetch while one is under way', async () => {
    mockGet.mockReturnValue(new Promise(() => {}))
    mount()
    now += FOCUS_RELOAD_INTERVAL_MS * 2
    switchBack()
    switchBack()
    expect(mockGet).toHaveBeenCalledTimes(1)
  })
})
