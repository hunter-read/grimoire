import { StrictMode, useState } from 'react'
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import useDebouncedSearch, { SEARCH_DELAY } from './useDebouncedSearch'

interface State {
  sort: string
  filters: { search?: string }
}

const start: State = { sort: 'name', filters: {} }

function open(wrapper?: typeof StrictMode) {
  const { result, unmount } = renderHook(
    () => {
      const [applied, replace] = useState<State>(start)
      return { applied, replace, box: useDebouncedSearch<State>(applied, replace) }
    },
    { wrapper }
  )
  return { now: () => result.current, unmount }
}

// Everything inside one act() is queued before any of it is drawn, as it is
// when a letter or the timer lands while the page is busy.
describe('useDebouncedSearch', () => {
  beforeEach(() => void vi.useFakeTimers())
  afterEach(() => void vi.useRealTimers())

  it('applies typed text after a pause', () => {
    const { now } = open(StrictMode)
    act(() => now().box.setSearch('dra'))
    expect(now().box.search).toBe('dra')
    expect(now().applied).toBe(start)
    act(() => void vi.advanceTimersByTime(SEARCH_DELAY))
    expect(now().applied.filters.search).toBe('dra')
  })

  it('keeps a letter typed after the timer fires but before the page is drawn', () => {
    const { now } = open(StrictMode)
    act(() => now().box.setSearch('dra'))
    act(() => {
      vi.advanceTimersByTime(SEARCH_DELAY)
      now().box.setSearch('drag')
    })
    expect(now().applied.filters.search).toBe('dra')
    expect(now().box.search).toBe('drag')
    act(() => void vi.advanceTimersByTime(SEARCH_DELAY))
    expect(now().applied.filters.search).toBe('drag')
  })

  it('keeps a letter typed right after another filter changes', () => {
    const { now } = open()
    act(() => {
      now().box.setState((state) => ({ ...state, sort: 'size' }))
      now().box.setSearch('d')
    })
    expect(now().box.state).toEqual({ sort: 'size', filters: { search: 'd' } })
  })

  it.each<[string, (box: ReturnType<ReturnType<typeof open>['now']>['box']) => void, string]>([
    ['the timer fires', () => void vi.advanceTimersByTime(SEARCH_DELAY), 'size'],
    ['a sort is picked', (box) => box.setState((s) => ({ ...s, sort: 'date' })), 'date'],
  ])('never puts typed text over a replaced state when %s', (_name, act2, sort) => {
    const { now } = open()
    act(() => now().box.setSearch('dragon'))
    act(() => {
      now().replace({ sort: 'size', filters: { search: 'tower' } })
      act2(now().box)
    })
    expect(now().applied).toEqual({ sort, filters: { search: 'tower' } })
    expect(now().box.search).toBe('tower')
    act(() => void vi.advanceTimersByTime(SEARCH_DELAY))
    expect(now().box.search).toBe('tower')
  })

  it('leaves no timer behind when the page is left', () => {
    const { now, unmount } = open()
    act(() => now().box.setSearch('dragon'))
    expect(vi.getTimerCount()).toBe(1)
    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
})
