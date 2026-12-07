import { describe, it, expect } from 'vitest'
import { evaluate, parse, ExpressionError } from './expressions'
import type { ExprContext, ExprValue } from './expressions'
import { MAX_EXPRESSION_LENGTH } from './expressions/parser'
import { roundHalfAway } from './expressions/functions'
import parity from '../../../../backend/tests/fixtures/formula_parity.json'

// The browser recomputes a sheet's formulas as you type and the server
// recomputes them before storing, so the two must give the same answer for
// every formula. backend/tests/fixtures/formula_parity.json is the one list of
// formulas and expected values; backend/tests/test_formula_parity.py runs the
// same list through the server's engine.

type ParityCase = { formula: string; context: ExprContext; expected: ExprValue }

const cases = parity.cases as ParityCase[]

describe('formula parity with the server', () => {
  it.each(cases.map((c, i) => [i, c.formula.slice(0, 40), c] as const))(
    '%i: %s',
    (_index, _label, { formula, context, expected }) => {
      const result = evaluate(formula, context, null)
      // -0 and 0 print the same, and JSON has only the one.
      expect(result === 0 ? 0 : result).toBe(expected)
    }
  )
})

describe('limits the server shares', () => {
  it('refuses an expression longer than the server parses', () => {
    const long = '1+'.repeat(MAX_EXPRESSION_LENGTH / 2) + '1'
    expect(() => parse(long)).toThrow(ExpressionError)
    expect(evaluate(long, {}, 'd')).toBe('d')
  })

  it('refuses a number literal past the length limit', () => {
    expect(() => parse('1'.repeat(33))).toThrow(/too long/)
  })

  it('reports nesting past the limit', () => {
    expect(() => parse('('.repeat(65) + '1' + ')'.repeat(65))).toThrow(/nested/)
  })
})

describe('roundHalfAway', () => {
  it.each([
    [2.5, 0, 3],
    [-2.5, 0, -3],
    [0.0045, 3, 0.005],
    [1e-7, 0, 0],
    [1e-7, 7, 1e-7],
    [123.456, 15, 123.456],
    [999.5, 0, 1000],
    [-0.4, 0, 0],
  ])('rounds %s to %s places as %s', (value, places, expected) => {
    expect(Object.is(roundHalfAway(value, places), expected)).toBe(true)
  })
})
