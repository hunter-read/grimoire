// The per-row forms' limits and the work budget they share. sum_each,
// max_each, min_each and count_each run a formula once per row of a list;
// this holds the row cap, the per-sheet work budget and the rows they visit.
// Evaluating one lives in evaluator.ts (evalEach), beside the walker it
// recurses into.
//
// Mirrors backend/services/characters/expressions/each.py. Keep the two in step:
// a change here almost always needs the same change there.

import { ExpressionError } from './values'
import type { ExprValue, Row } from './values'
import { listRows, resolveRefs } from './functions'

// --- per-row forms ----------------------------------------------------------
// `sum_each(equipment, row.ac_bonus, row.equipped)` works a formula out once per
// row of a list - a `list` field's rows, or the entries a `content_list` picks
// with the character's per-entry values on top - and folds the results. The
// second and later arguments are evaluated per row, with `row` naming that row
// and every other name still reading the character. They are formulas rather
// than quoted strings so validation still sees the field names they read.

/** The name a per-row formula reads its row through; it shadows a field. */
export const ROW_NAME = 'row'

/** Rows a single form visits; the rest are ignored. Nested forms multiply. */
export const MAX_EACH_ROWS = 1000

/**
 * Work the per-row forms may do in one sheet computation, shared by every form
 * in it - every computed value (across all of computeValues' passes),
 * condition and rule. A row costs
 * the size of the formulas run on it, and inside a form reading a value costs
 * its size (a list's length, a string's length / 100), whether a name reads it
 * or a call is handed it. Past it the formula yields its fallback. Mirrors
 * MAX_EACH_WORK on the server, which explains the figure.
 */
export const MAX_EACH_WORK = 1_000_000

export type EachWork = { left: number; refused: number; rows: ExprValue[] }

/**
 * The budget in progress, and the rows of the forms open in it; null outside
 * one. `row` reads the innermost open form's current row from here rather than
 * from a copy of the context, so a form costs nothing to start however many
 * fields the sheet has.
 *
 * Exported as a live binding: only withEachBudget below assigns it, and
 * evaluator.ts reads the current value through the import.
 */
export let eachWork: EachWork | null = null

/**
 * Run `fn` on one per-row budget, joining the one already open unless `fresh`
 * asks for a new one - computeValues does, so the validators evaluated after
 * it still have a budget of their own.
 */
export function withEachBudget<T>(fn: () => T, fresh = false): T {
  if (eachWork && !fresh) return fn()
  const previous = eachWork
  eachWork = { left: MAX_EACH_WORK, refused: 0, rows: [] }
  try {
    return fn()
  } finally {
    eachWork = previous
  }
}

export function spend(budget: EachWork, amount: number): void {
  budget.left -= amount
  if (budget.left < 0) {
    budget.refused += 1
    throw new ExpressionError('Per-row forms did too much work')
  }
}

/** How many times the open per-row budget has refused work; 0 outside one. */
export function eachWorkRefusals(): number {
  return eachWork ? eachWork.refused : 0
}

/** What reading `value` inside a per-row form costs. */
export function valueCost(value: unknown): number {
  if (Array.isArray(value)) return value.length
  if (value !== null && typeof value === 'object') return Object.keys(value).length
  if (typeof value === 'string') return Math.floor(value.length / 100)
  return 0
}

/** How many AST nodes a formula holds - what one row of it costs. */
export function nodeSize(node: unknown): number {
  let count = 0
  const stack: unknown[] = [node]
  while (stack.length) {
    const current = stack.pop()
    if (!Array.isArray(current)) continue
    // A node is a tuple tagged by a string; an args array is a plain list. A
    // name's path and a constant are leaves, as on the server.
    if (typeof current[0] === 'string') {
      count += 1
      if (current[0] !== 'name' && current[0] !== 'const') stack.push(...current.slice(1))
    } else {
      stack.push(...current)
    }
  }
  return count
}

const EACH_FORMS = ['sum_each', 'max_each', 'min_each', 'count_each'] as const
export type EachForm = (typeof EACH_FORMS)[number]

export function isEachForm(name: string): name is EachForm {
  return (EACH_FORMS as readonly string[]).includes(name)
}

export function eachRows(value: ExprValue, entries: ExprValue): Row[] {
  // Cut before filtering or resolving: a schema's own `default` for a list is
  // not held to the row cap, and a nested form would walk all of it each time.
  const items: ExprValue[] = (
    Array.isArray(value) ? value : value && typeof value === 'object' ? [value] : []
  ).slice(0, MAX_EACH_ROWS)
  const isRef = items.some(
    (item) =>
      !!item &&
      typeof item === 'object' &&
      !Array.isArray(item) &&
      ('_ref' in item || !!(item as Row)._inline)
  )
  return isRef ? resolveRefs(items, entries, true) : listRows(items)
}
