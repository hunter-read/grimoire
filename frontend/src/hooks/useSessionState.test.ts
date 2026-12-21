import { describe, it, expect, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { StrictMode } from 'react'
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

  it('stores nothing when set to the value it already holds', () => {
    const { result } = renderHook(() => useSessionState(KEY, 'initial'))
    act(() => result.current[1]('initial'))
    expect(sessionStorage.getItem(KEY)).toBeNull()
  })

  // A view kept mounted across a route-param change (one system to another on
  // the same route) passes a new key; it must act as a fresh mount with it.
  describe('when the key changes', () => {
    const A = 'grimoire:test:a'
    const B = 'grimoire:test:b'
    const renderKeyed = <T>(initial: T, opts?: { restore?: boolean }) =>
      renderHook(({ k }) => useSessionState(k, initial, opts), { initialProps: { k: A } })

    it("reads the new key's stored value", () => {
      sessionStorage.setItem(A, JSON.stringify('from a'))
      sessionStorage.setItem(B, JSON.stringify('from b'))
      const { result, rerender } = renderKeyed('initial')
      expect(result.current[0]).toBe('from a')
      rerender({ k: B })
      expect(result.current[0]).toBe('from b')
    })

    it('falls back to the initial value when the new key has nothing stored', () => {
      const { result, rerender } = renderKeyed('initial')
      act(() => result.current[1]('typed in a'))
      rerender({ k: B })
      expect(result.current[0]).toBe('initial')
    })

    it("never writes the old key's value under the new key", () => {
      sessionStorage.setItem(B, JSON.stringify('from b'))
      const { result, rerender } = renderKeyed('initial')
      act(() => result.current[1]('typed in a'))
      rerender({ k: B })
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('from b')
    })

    it('does not write an unset value under the new key', () => {
      const { result, rerender } = renderKeyed('initial')
      act(() => result.current[1]('typed in a'))
      rerender({ k: B })
      expect(sessionStorage.getItem(B)).toBeNull()
    })

    it('stores later changes under the new key only', () => {
      const { result, rerender } = renderKeyed('initial')
      act(() => result.current[1]('typed in a'))
      rerender({ k: B })
      act(() => result.current[1]('typed in b'))
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('typed in b')
    })

    // A set and a key change in one update: the value was meant for the old
    // key, and must not be dropped or land under the new one.
    it('stores a value set in the same update as the key change under the old key', () => {
      sessionStorage.setItem(B, JSON.stringify('from b'))
      const { result, rerender } = renderKeyed('initial')
      act(() => {
        result.current[1]('typed in a')
        rerender({ k: B })
      })
      expect(result.current[0]).toBe('from b')
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('from b')
    })

    it('stores that old-key value once, not again with later changes', () => {
      const { result, rerender } = renderKeyed('initial')
      act(() => {
        result.current[1]('typed in a')
        rerender({ k: B })
      })
      // Something else moves A on; a later change under B must leave it be.
      sessionStorage.setItem(A, JSON.stringify('newer a'))
      act(() => result.current[1]('typed in b'))
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('newer a')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('typed in b')
    })

    it('does not write an already-stored old-key value again on the change', () => {
      const { result, rerender } = renderKeyed('initial')
      act(() => result.current[1]('typed in a'))
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
      // Something else moves A on before the key changes.
      sessionStorage.setItem(A, JSON.stringify('newer a'))
      rerender({ k: B })
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('newer a')
    })

    it('stores a value set in the same update as the key change under StrictMode', () => {
      sessionStorage.setItem(B, JSON.stringify('from b'))
      const { result, rerender } = renderHook(({ k }) => useSessionState(k, 'initial'), {
        initialProps: { k: A },
        wrapper: StrictMode,
      })
      act(() => {
        result.current[1]('typed in a')
        rerender({ k: B })
      })
      expect(result.current[0]).toBe('from b')
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('from b')
    })

    it('stores each value under its own key along a chain of keys', () => {
      const C = 'grimoire:test:c'
      const { result, rerender } = renderKeyed('initial')
      // A set, then the key change, in one update at each step.
      act(() => {
        result.current[1]('typed in a')
        rerender({ k: B })
      })
      expect(result.current[0]).toBe('initial')
      act(() => {
        result.current[1]('typed in b')
        rerender({ k: C })
      })
      expect(result.current[0]).toBe('initial')
      act(() => result.current[1]('typed in c'))
      expect(result.current[0]).toBe('typed in c')
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('typed in b')
      expect(JSON.parse(sessionStorage.getItem(C)!)).toBe('typed in c')
      // And back to A reads what A was left at.
      rerender({ k: A })
      expect(result.current[0]).toBe('typed in a')
    })

    it('keeps the setter stable across the change', () => {
      const { result, rerender } = renderKeyed('initial')
      const setter = result.current[1]
      rerender({ k: B })
      expect(result.current[1]).toBe(setter)
    })

    it('rehydrates a Set for the new key', () => {
      sessionStorage.setItem(B, JSON.stringify(['x']))
      const { result, rerender } = renderKeyed(new Set<string>())
      rerender({ k: B })
      expect(result.current[0]).toBeInstanceOf(Set)
      expect([...result.current[0]]).toEqual(['x'])
    })

    it('starts the new key from the initial value and stores it when restore is false', () => {
      sessionStorage.setItem(B, JSON.stringify('old b'))
      const { result, rerender } = renderKeyed('', { restore: false })
      act(() => result.current[1]('typed in a'))
      rerender({ k: B })
      expect(result.current[0]).toBe('')
      expect(JSON.parse(sessionStorage.getItem(B)!)).toBe('')
      expect(JSON.parse(sessionStorage.getItem(A)!)).toBe('typed in a')
    })
  })
})
