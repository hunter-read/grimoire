import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { computeValues, evaluate, parse, ExpressionError } from '../expressions'
import type { ExpressionDocument } from '../expressions'
import {
  MAX_EXPRESSION_LENGTH,
  PARSE_CACHE_CHARACTERS,
  PARSE_CACHE_ENTRIES,
  ParseCache,
  setParseCache,
} from './parser'

// Counts how often a formula is actually parsed: every parse ends in a put.
class CountingCache extends ParseCache {
  parsed: string[] = []

  override put(...args: Parameters<ParseCache['put']>): void {
    this.parsed.push(args[0])
    super.put(...args)
  }
}

let cache: CountingCache
let previous: ParseCache

function useCache(next: CountingCache): CountingCache {
  setParseCache(next)
  cache = next
  return next
}

beforeEach(() => {
  cache = new CountingCache(PARSE_CACHE_ENTRIES, PARSE_CACHE_CHARACTERS)
  previous = setParseCache(cache)
})

afterEach(() => {
  setParseCache(previous)
})

describe('parse cache', () => {
  it('parses each computed formula once across passes and renders', () => {
    // Declared in reverse dependency order, so it takes several passes.
    const document: ExpressionDocument = {
      fields: { strength: { type: 'number' } },
      computed: { c: 'b + 1', b: 'a + 1', a: 'floor((strength - 10) / 2)' },
    }
    expect(computeValues(document, { strength: 16 })).toEqual({ a: 3, b: 4, c: 5 })
    expect([...cache.parsed].sort()).toEqual(['a + 1', 'b + 1', 'floor((strength - 10) / 2)'])

    expect(computeValues(document, { strength: 8 })).toEqual({ a: -1, b: 0, c: 1 })
    expect(cache.parsed).toHaveLength(3)
  })

  it('hands back the same AST for the same text', () => {
    expect(evaluate('x * 2', { x: 2 })).toBe(4)
    expect(evaluate('x * 2', { x: 5 })).toBe(10)
    expect(cache.parsed).toEqual(['x * 2'])
    expect(parse('x * 2')).toBe(parse('x * 2'))
  })

  it('leaves the cached AST unchanged by evaluation', () => {
    const formula = "sum_each(items, row.weight * row.qty) + max(a, b) + count_refs(spells, 'p')"
    const before = JSON.stringify(parse(formula))
    const context = { items: [{ weight: 2, qty: 3 }], a: 1, b: 4, spells: [] }
    expect(evaluate(formula, context)).toBe(10)
    expect(JSON.stringify(parse(formula))).toBe(before)
  })

  it('throws a fresh error with the same message for text that does not parse', () => {
    const errors: unknown[] = []
    for (let i = 0; i < 3; i += 1) {
      try {
        parse('floor(1')
      } catch (error) {
        errors.push(error)
      }
    }
    expect(cache.parsed).toEqual(['floor(1'])
    expect(errors).toHaveLength(3)
    expect(errors[0]).toBeInstanceOf(ExpressionError)
    expect(errors[0]).not.toBe(errors[1])
    expect((errors[1] as Error).message).toBe((errors[0] as Error).message)
    expect(evaluate('floor(1', {}, 'd')).toBe('d')
    expect(cache.parsed).toHaveLength(1)
  })

  it('refuses empty and overlong text before the cache', () => {
    expect(() => parse('   ')).toThrow('empty')
    expect(() => parse(null)).toThrow('empty')
    expect(() => parse('1'.repeat(MAX_EXPRESSION_LENGTH + 1))).toThrow('longer than')
    expect(cache.size).toBe(0)
  })
})

describe('parse cache bounds', () => {
  it('keeps at most the entry limit', () => {
    useCache(new CountingCache(3, 10_000))
    for (let n = 0; n < 10; n += 1) parse(`${n} + 1`)
    expect(cache.size).toBe(3)
    parse('9 + 1')
    expect(cache.parsed).toHaveLength(10)
    parse('0 + 1')
    expect(cache.parsed).toHaveLength(11)
  })

  it('keeps recently used entries', () => {
    useCache(new CountingCache(2, 10_000))
    parse('a')
    parse('b')
    parse('a')
    parse('c') // drops b
    expect(cache.parsed).toHaveLength(3)
    parse('a')
    expect(cache.parsed).toHaveLength(3)
    parse('b')
    expect(cache.parsed).toHaveLength(4)
  })

  it('keeps within the character budget', () => {
    useCache(new CountingCache(100, 20))
    for (const name of ['alpha', 'bravo', 'charlie', 'delta', 'echo']) parse(name)
    expect(cache.characters).toBeLessThanOrEqual(20)
    expect(cache.size).toBe(3)
  })

  it('still keeps one formula longer than the budget', () => {
    const small = new ParseCache(10, 5)
    small.put('long_name', { node: ['name', ['long_name']] })
    small.put('long_name', { node: ['name', ['long_name']] })
    expect(small.size).toBe(1)
    expect(small.characters).toBe('long_name'.length)
  })

  it('clears', () => {
    const small = new ParseCache(10, 100)
    small.put('a', { node: ['name', ['a']] })
    small.clear()
    expect(small.size).toBe(0)
    expect(small.characters).toBe(0)
    expect(small.get('a')).toBeUndefined()
  })
})
