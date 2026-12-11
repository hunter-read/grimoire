import { describe, it, expect } from 'vitest'
import { clampTo, numberOf } from './numberStep'

describe('numberOf', () => {
  it('reads numbers and numeric text', () => {
    expect(numberOf(3)).toBe(3)
    expect(numberOf('-2')).toBe(-2)
    expect(numberOf(' 7 ')).toBe(7)
  })

  it('is null for an empty or unreadable value', () => {
    for (const value of [null, undefined, '', '  ', 'abc', Number.NaN, Infinity, {}, true]) {
      expect(numberOf(value)).toBeNull()
    }
  })
})

describe('clampTo', () => {
  it('holds a value to whichever bounds there are', () => {
    expect(clampTo(5, 0, 3)).toBe(3)
    expect(clampTo(-1, 0, 3)).toBe(0)
    expect(clampTo(2, 0, 3)).toBe(2)
    expect(clampTo(99)).toBe(99)
    expect(clampTo(-5, undefined, 10)).toBe(-5)
  })
})
