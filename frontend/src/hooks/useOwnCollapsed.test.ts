import { describe, it, expect } from 'vitest'
import { renderHook } from '@testing-library/react'
import useOwnCollapsed from './useOwnCollapsed'
import type { FolderEntry } from './useMediaGallery'

const entry = (folder: string, ...subs: string[]) =>
  [folder, Object.fromEntries(subs.map((s) => [s, {}])), folder] as unknown as FolderEntry
const entries = [entry('A', '', 'x', 'y'), entry('B', 'x')]

describe('useOwnCollapsed', () => {
  it('gives each folder its own keys and no other', () => {
    const { result } = renderHook(() =>
      useOwnCollapsed(new Set(['A', 'A::x', 'B::x', 'C']), entries)
    )
    expect([...result.current.get('A')!]).toEqual(['A', 'A::x'])
    expect([...result.current.get('B')!]).toEqual(['B::x'])
  })

  it('keeps the set of a folder nothing changed in', () => {
    const { result, rerender } = renderHook(({ keys }) => useOwnCollapsed(new Set(keys), entries), {
      initialProps: { keys: ['A', 'B', 'B::x'] },
    })
    const [a, b] = [result.current.get('A'), result.current.get('B')]
    rerender({ keys: ['B', 'B::x'] })
    expect(result.current.get('B')).toBe(b)
    expect(result.current.get('A')).not.toBe(a)
    // The same number of keys, but another one.
    rerender({ keys: ['A::x', 'B', 'B::x'] })
    const x = result.current.get('A')
    rerender({ keys: ['A::y', 'B', 'B::x'] })
    expect(result.current.get('A')).not.toBe(x)
  })
})
