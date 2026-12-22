import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { renderHook, act, waitFor } from '@testing-library/react'
import type { ChangeEvent } from 'react'
import useSystemSearch, { type SystemSearch } from './useSystemSearch'
import api from '../api'

vi.mock('../api', () => ({ default: { get: vi.fn() } }))

// The raw transport is generic over the URL; the tests only need its mock.
const mockGet = vi.mocked(api.get) as unknown as Mock

const RESULTS = { books: [{ id: 'b1' }] }

const typeInto = (result: { current: SystemSearch }, value: string) =>
  act(() => {
    result.current.handleSearchInput({ target: { value } } as ChangeEvent<HTMLInputElement>)
  })

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers()
  sessionStorage.clear()
  mockGet.mockResolvedValue(RESULTS)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useSystemSearch', () => {
  it('starts empty and searches nothing', () => {
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    expect(result.current.searchQuery).toBe('')
    expect(result.current.searchResults).toBe(null)
    expect(api.get).not.toHaveBeenCalled()
  })

  it('debounces the request rather than firing per keystroke', async () => {
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'dr')
    typeInto(result, 'dra')
    typeInto(result, 'drag')
    expect(api.get).not.toHaveBeenCalled()

    act(() => vi.advanceTimersByTime(350))
    expect(api.get).toHaveBeenCalledTimes(1)
    expect(api.get).toHaveBeenCalledWith('/search?q=drag&system_id=sys1')
  })

  it('stores the results and clears the searching flag', async () => {
    vi.useRealTimers()
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'drag')
    await waitFor(() => expect(result.current.searchResults).toEqual(RESULTS))
    expect(result.current.searching).toBe(false)
  })

  // A single stray character should not cost a request.
  it('clears results instead of searching for a one-character query', () => {
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'd')
    act(() => vi.advanceTimersByTime(350))
    expect(api.get).not.toHaveBeenCalled()
    expect(result.current.searchResults).toBe(null)
  })

  it('url-encodes the query', () => {
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'a&b c')
    act(() => vi.advanceTimersByTime(350))
    expect(api.get).toHaveBeenCalledWith('/search?q=a%26b%20c&system_id=sys1')
  })

  it('keeps searching false when the request fails', async () => {
    vi.useRealTimers()
    mockGet.mockRejectedValue(new Error('boom'))
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'drag')
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    await waitFor(() => expect(result.current.searching).toBe(false))
    expect(result.current.searchResults).toBe(null)
  })

  it('clearSearch empties the box, the results, and any pending request', () => {
    const { result } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'drag')
    act(() => {
      result.current.clearSearch()
    })
    act(() => vi.advanceTimersByTime(350))
    expect(result.current.searchQuery).toBe('')
    expect(result.current.searchResults).toBe(null)
    expect(api.get).not.toHaveBeenCalled()
  })

  it('re-runs a restored query on mount when returning to the view', async () => {
    vi.useRealTimers()
    sessionStorage.setItem('grimoire:system:sys1:search-query', JSON.stringify('drag'))
    renderHook(() => useSystemSearch('sys1', true))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/search?q=drag&system_id=sys1'))
  })

  it('does not re-run a stored query on a fresh visit', () => {
    sessionStorage.setItem('grimoire:system:sys1:search-query', JSON.stringify('drag'))
    renderHook(() => useSystemSearch('sys1', false))
    expect(api.get).not.toHaveBeenCalled()
  })

  // Search, open a result, leave for the library, come back to the system
  // fresh, open a book off the shelf, press back: the old search came back,
  // because the fresh visit never replaced it in storage.
  it('returns to the latest visit, not a search from an earlier one', () => {
    const first = renderHook(() => useSystemSearch('sys1', false))
    typeInto(first.result, 'drag')
    first.unmount() // into the reader, then away to the library

    renderHook(() => useSystemSearch('sys1', false)).unmount() // fresh visit, box untouched

    const back = renderHook(() => useSystemSearch('sys1', true)) // back from the reader
    expect(back.result.current.searchQuery).toBe('')
    act(() => vi.advanceTimersByTime(350))
    expect(api.get).not.toHaveBeenCalled()
  })

  // Leaving the view mid-debounce must not fire a stray request.
  it('drops a pending search when the view unmounts', () => {
    const { result, unmount } = renderHook(() => useSystemSearch('sys1', false))
    typeInto(result, 'drag')
    unmount()
    act(() => vi.advanceTimersByTime(350))
    expect(api.get).not.toHaveBeenCalled()
  })

  describe('an older search answering after a newer one', () => {
    // A request resolved by hand, so the test decides which answers first.
    const deferred = () => {
      let resolve!: (value: unknown) => void
      let reject!: (reason: unknown) => void
      const promise = new Promise((res, rej) => {
        resolve = res
        reject = rej
      })
      return { promise, resolve, reject }
    }
    const search = (result: { current: SystemSearch }, value: string) => {
      typeInto(result, value)
      act(() => vi.advanceTimersByTime(350))
    }

    it('keeps the newer results', async () => {
      const older = deferred()
      const newer = deferred()
      mockGet.mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise)
      const { result } = renderHook(() => useSystemSearch('sys1', false))
      search(result, 'the attack')
      search(result, 'title:strahd')
      await act(async () => newer.resolve({ query: 'title:strahd' }))
      await act(async () => older.resolve({ query: 'the attack' }))
      expect(result.current.searchResults).toEqual({ query: 'title:strahd' })
      expect(result.current.searching).toBe(false)
    })

    it('lets a failed older search leave the newer one running', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise).mockReturnValueOnce(new Promise(() => {}))
      const { result } = renderHook(() => useSystemSearch('sys1', false))
      search(result, 'the attack')
      search(result, 'title:strahd')
      await act(async () => older.reject(new Error('timed out')))
      expect(result.current.searching).toBe(true)
    })

    it('stays empty when the box was cleared while it ran', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise)
      const { result } = renderHook(() => useSystemSearch('sys1', false))
      search(result, 'the attack')
      act(() => result.current.clearSearch())
      expect(result.current.searching).toBe(false)
      await act(async () => older.resolve({ query: 'the attack' }))
      expect(result.current.searchResults).toBe(null)
      expect(result.current.searching).toBe(false)
    })

    it('stays empty when the box was emptied by typing while it ran', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise)
      const { result } = renderHook(() => useSystemSearch('sys1', false))
      search(result, 'the attack')
      search(result, '')
      expect(result.current.searching).toBe(false)
      await act(async () => older.resolve({ query: 'the attack' }))
      expect(result.current.searchResults).toBe(null)
    })

    it("drops another system's answer", async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise)
      const { result, rerender } = renderHook(({ id }) => useSystemSearch(id, false), {
        initialProps: { id: 'sys1' },
      })
      search(result, 'the attack')
      rerender({ id: 'sys2' })
      expect(result.current.searching).toBe(false)
      await act(async () => older.resolve({ query: 'the attack' }))
      expect(result.current.searchResults).toBe(null)
      expect(result.current.searching).toBe(false)
    })

    it('drops an answer landing in the moment after the box is emptied', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise)
      const { result } = renderHook(() => useSystemSearch('sys1', false))
      search(result, 'the attack')
      // Emptied by typing, and the old answer lands at once - before any
      // debounce would have run.
      typeInto(result, '')
      await act(async () => older.resolve({ query: 'the attack' }))
      expect(result.current.searchResults).toBe(null)
      expect(result.current.searching).toBe(false)
    })

    it("never shows one system's results under the next, even for a render", async () => {
      // The view stays mounted from one system to the next: every render is
      // recorded, so a single stale frame would show up here.
      const renders: [string, unknown][] = []
      const { result, rerender } = renderHook(
        ({ id }) => {
          const search = useSystemSearch(id, false)
          renders.push([id, search.searchResults])
          return search
        },
        { initialProps: { id: 'sys1' } }
      )
      search(result, 'drag')
      await act(async () => {})
      expect(result.current.searchResults).toEqual(RESULTS)
      rerender({ id: 'sys2' })
      expect(renders.filter(([id, r]) => id === 'sys2' && r !== null)).toEqual([])
    })

    // The view stays mounted from system to system, and the restore flag is
    // how the mount began: after a return from the reader it stays set, but a
    // later click to another system is still a fresh arrival.
    it('starts another system empty, even in a mount that was a return', () => {
      sessionStorage.setItem('grimoire:system:sys1:search-query', JSON.stringify('drag'))
      sessionStorage.setItem('grimoire:system:sys2:search-query', JSON.stringify('wyrm'))
      const { result, rerender } = renderHook(({ id }) => useSystemSearch(id, true), {
        initialProps: { id: 'sys1' },
      })
      expect(result.current.searchQuery).toBe('drag')
      mockGet.mockClear()
      rerender({ id: 'sys2' })
      expect(result.current.searchQuery).toBe('')
      expect(api.get).not.toHaveBeenCalled()
      // And the empty box is what this visit leaves behind for a later return.
      expect(sessionStorage.getItem('grimoire:system:sys2:search-query')).toBe('""')
    })

    it('arrives at another system fresh with nothing searched', () => {
      sessionStorage.setItem('grimoire:system:sys2:search-query', JSON.stringify('wyrm'))
      const { result, rerender } = renderHook(({ id, restore }) => useSystemSearch(id, restore), {
        initialProps: { id: 'sys1', restore: false },
      })
      rerender({ id: 'sys2', restore: false })
      expect(result.current.searchQuery).toBe('')
      expect(api.get).not.toHaveBeenCalled()
    })

    it('drops a search still waiting to fire when the system changes', () => {
      const { result, rerender } = renderHook(({ id }) => useSystemSearch(id, false), {
        initialProps: { id: 'sys1' },
      })
      typeInto(result, 'drag')
      rerender({ id: 'sys2' })
      act(() => vi.advanceTimersByTime(350))
      expect(api.get).not.toHaveBeenCalled()
    })
  })
})
