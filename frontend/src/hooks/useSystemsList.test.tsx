import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import useSystemsList, { LIST_AGE_MS } from './useSystemsList'
import { GATHER_MS } from './useLiveUpdates'
import { LIBRARY_CHANGED } from './useFileActions'
import { forgetSystems } from '../utils/systemsListCache'
import api from '../api'
import { installLive, sayHello, tell, uninstallLive } from '../test/fakeLive'

vi.mock('../api', () => ({ default: { get: vi.fn() } }))

let mockUser: Record<string, unknown> | null = null
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: mockUser }) }))

const mockGet = vi.mocked(api.get) as unknown as Mock

/** A request answered by hand. */
function pending() {
  let resolve!: (rows: unknown) => void
  let reject!: (error: Error) => void
  mockGet.mockReturnValueOnce(
    new Promise((res, rej) => {
      resolve = res
      reject = rej
    })
  )
  return { resolve, reject }
}

const names = (list: { systems: { name: string }[] | null }) => list.systems?.map((s) => s.name)

/** Load the Library once and leave it, so its list is kept. */
async function visit(rows: unknown[]) {
  mockGet.mockResolvedValueOnce(rows)
  const { result, unmount } = renderHook(() => useSystemsList('ttrpg'))
  await waitFor(() => expect(result.current.systems).not.toBeNull())
  unmount()
}

describe('useSystemsList', () => {
  beforeEach(() => {
    mockGet.mockReset()
    forgetSystems()
    mockUser = { id: 'u1', role: 'admin', allow_explicit: true }
  })

  it('puts back the fields the server leaves out of a card row', async () => {
    mockGet.mockResolvedValue([{ id: 'a', name: 'A', book_count: 2 }])
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    expect(result.current.systems).toBeNull()
    await waitFor(() => expect(result.current.systems).toHaveLength(1))
    expect(result.current.systems![0]).toMatchObject({
      book_count: 2,
      child_count: 0,
      tags: [],
      container_kind: '',
      parent_id: null,
      is_explicit: false,
    })
  })

  it('shows the last list at once on return, then the fresh one', async () => {
    await visit([{ id: 'a', name: 'Old' }])
    const fresh = pending()
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    expect(names(result.current)).toEqual(['Old'])
    await act(async () => fresh.resolve([{ id: 'a', name: 'New' }]))
    expect(names(result.current)).toEqual(['New'])
  })

  it('keeps showing the last list when the refresh fails', async () => {
    await visit([{ id: 'a', name: 'Old' }])
    const fresh = pending()
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    await act(async () => fresh.reject(new Error('offline')))
    expect(result.current.failed).toBe(true)
    expect(names(result.current)).toEqual(['Old'])
  })

  it('keeps the Library and the Armory apart', async () => {
    await visit([{ id: 'a', name: 'Old' }])
    pending()
    const { result } = renderHook(() => useSystemsList('wargame'))
    expect(result.current.systems).toBeNull()
  })

  it.each([
    ['another account', { id: 'u2', role: 'admin', allow_explicit: true }],
    ['another role', { id: 'u1', role: 'player', allow_explicit: true }],
    ['explicit content turned off', { id: 'u1', role: 'admin', allow_explicit: false }],
  ])('never shows a list kept for %s', async (_, next) => {
    await visit([{ id: 'a', name: 'Old' }])
    mockUser = next
    pending()
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    expect(result.current.systems).toBeNull()
  })

  it('drops the kept list when files change while the Library is closed', async () => {
    await visit([{ id: 'a', name: 'Old' }])
    act(() => void window.dispatchEvent(new CustomEvent(LIBRARY_CHANGED)))
    pending()
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    expect(result.current.systems).toBeNull()
  })

  it('loads again, still showing the list, when files change while it is open', async () => {
    mockGet.mockResolvedValueOnce([{ id: 'a', name: 'Old' }])
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    await waitFor(() => expect(names(result.current)).toEqual(['Old']))
    const fresh = pending()
    act(() => void window.dispatchEvent(new CustomEvent(LIBRARY_CHANGED)))
    expect(names(result.current)).toEqual(['Old'])
    await act(async () => fresh.resolve([{ id: 'a', name: 'New' }]))
    expect(names(result.current)).toEqual(['New'])
  })

  it('still shows the kept list when files change before the first refresh lands', async () => {
    await visit([{ id: 'a', name: 'Old' }])
    pending()
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    const fresh = pending()
    act(() => void window.dispatchEvent(new CustomEvent(LIBRARY_CHANGED)))
    expect(names(result.current)).toEqual(['Old'])
    await act(async () => fresh.resolve([{ id: 'a', name: 'New' }]))
    expect(names(result.current)).toEqual(['New'])
  })

  it('keeps an edit made while a refresh was on its way', async () => {
    await visit([{ id: 'a', name: 'Old' }])
    const stale = pending()
    const { result, unmount } = renderHook(() => useSystemsList('ttrpg'))
    act(() =>
      result.current.setSystems((prev) => prev && prev.map((s) => ({ ...s, name: 'Edited' })))
    )
    const again = pending()
    await act(async () => stale.resolve([{ id: 'a', name: 'Old' }]))
    expect(names(result.current)).toEqual(['Edited'])
    expect(mockGet).toHaveBeenCalledTimes(3)
    await act(async () => again.resolve([{ id: 'a', name: 'Edited' }]))
    unmount()

    // The edit is in the kept list too.
    pending()
    const back = renderHook(() => useSystemsList('ttrpg'))
    expect(names(back.result.current)).toEqual(['Edited'])
  })
})

describe('useSystemsList with live updates', () => {
  beforeEach(() => {
    mockGet.mockReset()
    forgetSystems()
    mockUser = { id: 'u1', role: 'player' }
    installLive()
  })
  afterEach(uninstallLive)

  it('adds what a scan found, keeping the list on screen meanwhile', async () => {
    mockGet.mockResolvedValue([{ id: 'a', name: 'A' }])
    const { result } = renderHook(() => useSystemsList('ttrpg'))
    await waitFor(() => expect(names(result.current)).toEqual(['A']))
    sayHello()
    const next = pending()
    tell({ type: 'library.updated' })
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2))
    expect(names(result.current)).toEqual(['A'])
    await act(async () =>
      next.resolve([
        { id: 'a', name: 'A' },
        { id: 'b', name: 'B' },
      ])
    )
    expect(names(result.current)).toEqual(['A', 'B'])
  })

  it('is loaded again after a gap only once it is old', async () => {
    vi.useFakeTimers()
    try {
      mockGet.mockResolvedValue([{ id: 'a', name: 'A' }])
      renderHook(() => useSystemsList('ttrpg'))
      sayHello({ type: 'resync' })
      await act(() => vi.advanceTimersByTimeAsync(GATHER_MS))
      expect(mockGet).toHaveBeenCalledTimes(1)
      vi.setSystemTime(Date.now() + LIST_AGE_MS)
      tell({ type: 'resync' })
      await act(() => vi.advanceTimersByTimeAsync(GATHER_MS))
      expect(mockGet).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })
})
