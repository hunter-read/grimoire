import { describe, it, expect, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import useSessionState from './useSessionState'

const KEY = 'grimoire:test-key'

describe('useSessionState', () => {
  beforeEach(() => {
    sessionStorage.clear()
  })

  it('returns the initial value when nothing is stored', () => {
    const { result } = renderHook(() => useSessionState(KEY, 'default'))
    expect(result.current[0]).toBe('default')
  })

  it('rehydrates from sessionStorage on mount', () => {
    sessionStorage.setItem(KEY, JSON.stringify('stored'))
    const { result } = renderHook(() => useSessionState(KEY, 'default'))
    expect(result.current[0]).toBe('stored')
  })

  it('persists a new value to sessionStorage', () => {
    const { result } = renderHook(() => useSessionState(KEY, 'initial'))
    act(() => result.current[1]('updated'))
    expect(sessionStorage.getItem(KEY)).toBe(JSON.stringify('updated'))
  })

  it('keeps the same setter across renders, like useState', () => {
    const { result } = renderHook(() => useSessionState(KEY, 'initial'))
    const setter = result.current[1]
    act(() => setter('updated'))
    expect(result.current[0]).toBe('updated')
    expect(result.current[1]).toBe(setter)
  })

  it('does NOT write to sessionStorage until setValue is called', () => {
    renderHook(() => useSessionState(KEY, 'initial'))
    expect(sessionStorage.getItem(KEY)).toBeNull()
  })

  it('handles number values', () => {
    const { result } = renderHook(() => useSessionState(KEY, 0))
    act(() => result.current[1](42))
    expect(sessionStorage.getItem(KEY)).toBe('42')
    const { result: r2 } = renderHook(() => useSessionState(KEY, 0))
    expect(r2.current[0]).toBe(42)
  })

  it('handles boolean values', () => {
    const { result } = renderHook(() => useSessionState(KEY, false))
    act(() => result.current[1](true))
    const { result: r2 } = renderHook(() => useSessionState(KEY, false))
    expect(r2.current[0]).toBe(true)
  })

  it('handles object values', () => {
    const obj = { a: 1, b: 'hello' }
    const { result } = renderHook(() => useSessionState(KEY, {}))
    act(() => result.current[1](obj))
    const { result: r2 } = renderHook(() => useSessionState(KEY, {}))
    expect(r2.current[0]).toEqual(obj)
  })

  it('returns the initial value when stored JSON is invalid', () => {
    sessionStorage.setItem(KEY, 'not-json{{{')
    const { result } = renderHook(() => useSessionState(KEY, 'fallback'))
    expect(result.current[0]).toBe('fallback')
  })

  describe('Set support', () => {
    it('returns the initial Set when nothing is stored', () => {
      const { result } = renderHook(() => useSessionState(KEY, new Set(['a', 'b'])))
      expect(result.current[0]).toBeInstanceOf(Set)
      expect([...result.current[0]]).toEqual(['a', 'b'])
    })

    it('rehydrates a Set from sessionStorage', () => {
      sessionStorage.setItem(KEY, JSON.stringify(['x', 'y']))
      const { result } = renderHook(() => useSessionState(KEY, new Set()))
      expect(result.current[0]).toBeInstanceOf(Set)
      expect(result.current[0].has('x')).toBe(true)
      expect(result.current[0].has('y')).toBe(true)
    })

    it('persists a Set as a JSON array', () => {
      const { result } = renderHook(() => useSessionState(KEY, new Set()))
      act(() => result.current[1](new Set(['foo', 'bar'])))
      const stored = JSON.parse(sessionStorage.getItem(KEY)!)
      expect(Array.isArray(stored)).toBe(true)
      expect(stored).toContain('foo')
      expect(stored).toContain('bar')
    })

    it('empty Set is stored and rehydrated correctly', () => {
      const { result } = renderHook(() => useSessionState(KEY, new Set(['seed'])))
      act(() => result.current[1](new Set()))
      const { result: r2 } = renderHook(() => useSessionState(KEY, new Set(['seed'])))
      expect(r2.current[0]).toBeInstanceOf(Set)
      expect(r2.current[0].size).toBe(0)
    })

    it('does not write an object default to storage before it is set', () => {
      renderHook(() => useSessionState(KEY, new Set()))
      expect(sessionStorage.getItem(KEY)).toBeNull()
    })
  })

  describe('restore option', () => {
    it('ignores the stored value when restore is false', () => {
      sessionStorage.setItem(KEY, JSON.stringify('stored'))
      const { result } = renderHook(() => useSessionState(KEY, 'initial', { restore: false }))
      expect(result.current[0]).toBe('initial')
    })

    it('still writes updates to storage when restore is false', () => {
      sessionStorage.setItem(KEY, JSON.stringify('stored'))
      const { result } = renderHook(() => useSessionState(KEY, 'initial', { restore: false }))
      act(() => result.current[1]('typed'))
      expect(JSON.parse(sessionStorage.getItem(KEY)!)).toBe('typed')
      // A later mount that *does* restore sees the value written above.
      const { result: r2 } = renderHook(() => useSessionState(KEY, 'initial'))
      expect(r2.current[0]).toBe('typed')
    })

    // The bug behind "back from a book brings up an old search": a fresh visit
    // that never touched the value left the previous visit's in storage, so the
    // next return trip read that back instead of what this visit showed.
    it('replaces the stored value with the initial one when restore is false', () => {
      sessionStorage.setItem(KEY, JSON.stringify('old search'))
      renderHook(() => useSessionState(KEY, '', { restore: false }))
      expect(JSON.parse(sessionStorage.getItem(KEY)!)).toBe('')
      // The return trip now restores this visit's (empty) state.
      const { result } = renderHook(() => useSessionState(KEY, 'unused'))
      expect(result.current[0]).toBe('')
    })

    it('replaces a stored Set the same way', () => {
      sessionStorage.setItem(KEY, JSON.stringify(['old']))
      renderHook(() => useSessionState(KEY, new Set<string>(), { restore: false }))
      expect(JSON.parse(sessionStorage.getItem(KEY)!)).toEqual([])
    })

    it('leaves storage alone on a restoring mount until the value changes', () => {
      sessionStorage.setItem(KEY, JSON.stringify('stored'))
      renderHook(() => useSessionState(KEY, 'initial'))
      expect(JSON.parse(sessionStorage.getItem(KEY)!)).toBe('stored')
    })

    it('restores by default', () => {
      sessionStorage.setItem(KEY, JSON.stringify('stored'))
      const { result } = renderHook(() => useSessionState(KEY, 'initial'))
      expect(result.current[0]).toBe('stored')
    })
  })
})
