import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { installLive, openStreams, sayHello, tell, uninstallLive } from '../test/fakeLive'
import type { LiveEvent } from '../lib/liveEvents'
import { IDLE_AFTER_MS } from '../lib/userActivity'
import useLiveUpdates, { GATHER_MS, useIsLive } from './useLiveUpdates'

const wait = (ms = GATHER_MS) => act(() => vi.advanceTimersByTimeAsync(ms))
const isNote = (event: LiveEvent) => event.type === 'note.updated'

beforeEach(() => {
  vi.useFakeTimers()
  installLive()
})
afterEach(() => {
  uninstallLive()
  vi.useRealTimers()
})

describe('useLiveUpdates', () => {
  it('answers a burst of changes with one refresh', async () => {
    const refresh = vi.fn()
    renderHook(() => useLiveUpdates(isNote, refresh))
    sayHello()
    tell({ type: 'note.updated' }, { type: 'note.updated' }, { type: 'character.updated' })
    expect(refresh).not.toHaveBeenCalled()
    await wait()
    expect(refresh).toHaveBeenCalledOnce()
    await wait(GATHER_MS * 4)
    expect(refresh).toHaveBeenCalledOnce()
  })

  it('leaves what it does not match alone', async () => {
    const refresh = vi.fn()
    renderHook(() => useLiveUpdates(isNote, refresh))
    sayHello({ type: 'character.updated' })
    await wait()
    expect(refresh).not.toHaveBeenCalled()
  })

  it('refreshes when events may have been missed', async () => {
    const refresh = vi.fn()
    renderHook(() => useLiveUpdates(isNote, refresh))
    sayHello({ type: 'resync' })
    await wait()
    expect(refresh).toHaveBeenCalledOnce()
  })

  it('runs once more after a change during a refresh, never two at a time', async () => {
    const answers: (() => void)[] = []
    const refresh = vi.fn(() => new Promise<void>((resolve) => answers.push(resolve)))
    renderHook(() => useLiveUpdates(isNote, refresh))
    sayHello({ type: 'note.updated' })
    await wait()
    tell({ type: 'note.updated' }, { type: 'note.updated' })
    await wait(GATHER_MS * 4)
    expect(refresh).toHaveBeenCalledTimes(1)
    answers[0]()
    await wait()
    expect(refresh).toHaveBeenCalledTimes(2)
    answers[1]()
    await wait(GATHER_MS * 4)
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('carries on after a refresh that failed', async () => {
    const refresh = vi.fn().mockRejectedValueOnce(new Error('offline'))
    renderHook(() => useLiveUpdates(isNote, refresh))
    sayHello({ type: 'note.updated' })
    await wait()
    tell({ type: 'note.updated' })
    await wait()
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('stops with the page', async () => {
    const refresh = vi.fn()
    const { unmount } = renderHook(() => useLiveUpdates(isNote, refresh))
    sayHello({ type: 'note.updated' })
    unmount()
    await wait()
    expect(refresh).not.toHaveBeenCalled()
  })

  it('can wait for somebody to be there, and then catches up', async () => {
    const refresh = vi.fn()
    renderHook(() => useLiveUpdates(isNote, refresh, { whileActive: true }))
    sayHello()
    vi.setSystemTime(Date.now() + IDLE_AFTER_MS)
    tell({ type: 'note.updated' })
    await wait()
    expect(refresh).not.toHaveBeenCalled()

    act(() => void window.dispatchEvent(new Event('pointermove')))
    await wait()
    expect(refresh).toHaveBeenCalledOnce()

    // Nothing missed, nothing to catch up on.
    vi.setSystemTime(Date.now() + IDLE_AFTER_MS)
    act(() => void window.dispatchEvent(new Event('pointermove')))
    await wait()
    expect(refresh).toHaveBeenCalledOnce()
  })
})

describe('useIsLive', () => {
  it('follows the stream', () => {
    const { result } = renderHook(() => useIsLive())
    expect(result.current).toBe(false)
    sayHello()
    expect(result.current).toBe(true)
    act(() => openStreams()[0].onerror!())
    expect(result.current).toBe(false)
  })
})
