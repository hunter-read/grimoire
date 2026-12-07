// Walking a parsed formula against a character's field values. The walker
// understands exactly the node types parser.ts produces and nothing else; a
// formula that cannot be worked out yields the caller's fallback.
//
// Mirrors backend/services/characters/expressions/evaluator.py. Keep the two in step:
// a change here almost always needs the same change there.

import { ExpressionError, bounded, equal, toNumber, truthy } from './values'
import type { ExprContext, ExprValue } from './values'
import { CALLABLE, ENTRY_AWARE } from './functions'
import { ROW_NAME, eachRows, eachWork, nodeSize, spend, valueCost, withEachBudget } from './each'
import type { EachForm } from './each'
import { parse } from './parser'
import type { ExprNode } from './parser'

// --- evaluation -----------------------------------------------------------

function lookup(path: string[], context: unknown): ExprValue {
  // Inside a per-row form `row` is that form's current row, and every read
  // there is paid for by its size.
  const work = eachWork
  if (work?.rows.length) {
    const scope = path[0] === ROW_NAME ? { [ROW_NAME]: work.rows[work.rows.length - 1] } : context
    const value = lookupIn(path, scope)
    spend(work, valueCost(value))
    return value
  }
  return lookupIn(path, context)
}

function lookupIn(path: string[], context: unknown): ExprValue {
  let current: unknown = context
  for (const key of path) {
    // Own properties only: a path must not be able to walk up a prototype
    // chain and read something that is not sheet data.
    if (!current || typeof current !== 'object') return 0
    if (!Object.prototype.hasOwnProperty.call(current, key)) return 0
    current = (current as Record<string, unknown>)[key]
    if (current === null || current === undefined) return 0
  }
  return current as ExprValue
}

function evalEach(name: EachForm, args: ExprNode[], context: ExprContext | undefined): ExprValue {
  // evaluate() is the only way in, and it always sets a budget up.
  const budget = eachWork
  if (!budget) throw new ExpressionError('Per-row form outside an evaluation')
  if (!args.length) return 0
  const rows = eachRows(evalNode(args[0], context), context?._entries as ExprValue)
  let formula: ExprNode | null
  let where: ExprNode | null
  let rest: ExprNode[]
  if (name === 'count_each') {
    formula = null
    where = args[1] ?? null
    rest = args.slice(2)
  } else {
    if (args.length < 2) return 0
    formula = args[1]
    where = args[2] ?? null
    rest = args.slice(3)
  }
  // Only max_each/min_each take one more argument: what an empty list yields.
  if (rest.length > (name === 'max_each' || name === 'min_each' ? 1 : 0)) return 0

  const results: number[] = []
  if (rows.length) {
    const perRow = 1 + (where ? nodeSize(where) : 0) + (formula ? nodeSize(formula) : 0)
    budget.rows.push(null)
    try {
      for (const row of rows) {
        spend(budget, perRow)
        budget.rows[budget.rows.length - 1] = row
        if (where && !truthy(evalNode(where, context))) continue
        results.push(formula ? toNumber(evalNode(formula, context)) : 1)
      }
    } finally {
      budget.rows.pop()
    }
  }
  if (name === 'sum_each' || name === 'count_each') {
    return results.reduce((total, value) => total + value, 0)
  }
  if (!results.length) return rest.length ? evalNode(rest[0], context) : 0
  return name === 'max_each' ? Math.max(...results) : Math.min(...results)
}

function evalNode(node: ExprNode, context: ExprContext | undefined): ExprValue {
  const [kind] = node

  switch (node[0]) {
    case 'const':
      return node[1]
    case 'name':
      return lookup(node[1], context)
    case 'neg':
      return bounded(-toNumber(evalNode(node[1], context)))
    case 'not':
      return !truthy(evalNode(node[1], context))
    case 'and':
      return truthy(evalNode(node[1], context)) && truthy(evalNode(node[2], context))
    case 'or':
      return truthy(evalNode(node[1], context)) || truthy(evalNode(node[2], context))
    case 'cond':
      return evalNode(truthy(evalNode(node[1], context)) ? node[2] : node[3], context)
    case 'compare': {
      const op = node[1]
      const left = evalNode(node[2], context)
      const right = evalNode(node[3], context)
      if (op === '==') return equal(left, right)
      if (op === '!=') return !equal(left, right)
      const a = toNumber(left)
      const b = toNumber(right)
      if (op === '<') return a < b
      if (op === '<=') return a <= b
      if (op === '>') return a > b
      return a >= b
    }
    case 'call': {
      const name = node[1]
      const args = node[2].map((arg) => evalNode(arg, context))
      if (eachWork?.rows.length) {
        // Inside a per-row form a call runs once per row, so what it reads is
        // paid for on every one of them.
        spend(
          eachWork,
          args.reduce((cost: number, arg) => cost + valueCost(arg), 1)
        )
      }
      // The catalog functions need the resolved entries. JS has no keyword
      // arguments, so the gap is filled with `undefined` rather than null —
      // `undefined` lets each parameter's own default apply, where null would
      // override it (which is how count_refs(spells, 'prepared') came to count
      // entries whose `prepared` was null rather than true).
      const entryPosition = ENTRY_AWARE[name]
      if (entryPosition) {
        // More arguments than the function takes: the server's keyword
        // `entries` collides with the extra one and reads as 0, so here too.
        if (args.length >= entryPosition) return 0
        while (args.length < entryPosition - 1) args.push(undefined)
        args[entryPosition - 1] = context?._entries as ExprValue
      }
      let result: ExprValue
      try {
        result = CALLABLE[name](...args)
      } catch (error) {
        // A bound passed inside a function fails the formula, as on the
        // server; anything else a function trips on reads as 0.
        if (error instanceof ExpressionError) throw error
        return 0
      }
      return bounded(result)
    }
    case 'each':
      return bounded(evalEach(node[1], node[2], context))
    case 'binary': {
      const op = node[1]
      // Operands are bounded too, as on the server: a field value can arrive
      // larger than any formula could produce.
      const left = bounded(toNumber(evalNode(node[2], context)))
      const right = bounded(toNumber(evalNode(node[3], context)))
      if (op === '+') return bounded(left + right)
      if (op === '-') return bounded(left - right)
      if (op === '*') return bounded(left * right)
      // Division by zero is routine on a half-filled sheet — see the note in
      // values.ts. Integer results stay integral so modifiers print cleanly.
      if (op === '/') return right === 0 ? 0 : bounded(left / right)
      if (op === '%') return right === 0 ? 0 : flooredRemainder(left, right)
      return 0
    }
    default:
      throw new ExpressionError(`Unsupported node ${kind}`)
  }
}

// The remainder takes the divisor's sign, as Python's `%` does, so `x % 2`
// stays 0 or 1 for a negative x. JavaScript's own `%` takes the dividend's.
function flooredRemainder(left: number, right: number): number {
  const remainder = left % right
  if (remainder === 0) return 0 // never -0
  return remainder < 0 !== right < 0 ? remainder + right : remainder
}

export function evaluate<F = number>(
  source: unknown,
  context?: ExprContext,
  fallback: F | number = 0
): ExprValue | F {
  let node: ExprNode
  try {
    node = Array.isArray(source) ? (source as ExprNode) : parse(source)
  } catch {
    return fallback
  }
  try {
    return withEachBudget(() => evalNode(node, context))
  } catch {
    return fallback
  }
}
