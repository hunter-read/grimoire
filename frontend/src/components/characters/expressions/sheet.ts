// Working a whole sheet out with the formula language: the context formulas
// read (with `default_from` values derived), computed values, validators and
// `visible_if` conditions.
//
// This module's twin is not in the backend expressions package but in
// backend/services/characters/schema/evaluation.py (`_build_context`,
// `compute_values`, `run_validators`, `visible_fields`), which the notes below
// name function by function. Keep the two in step.

import type { ValidatorResult } from '../ValidatorMessages'
import { truthy } from './values'
import type { ExprContext, ExprValue } from './values'
import { eachWorkRefusals, withEachBudget } from './each'
import { evaluate } from './evaluator'

// A computed value may depend on another, and a schema author should not have
// to declare them in dependency order. Repeated passes until nothing changes is
// simpler than a topological sort and degrades gracefully on a cyclic schema
// rather than failing to render one.
const MAX_PASSES = 12

/** The parts of a field definition the formula language reads. */
interface ExpressionField {
  type?: string
  default?: unknown
  default_from?: unknown
  visible_if?: unknown
  columns?: unknown
}

/** A `list` column, as far as working out its `default_from` needs. */
export interface DerivableColumn {
  key?: string
  type?: string
  default?: unknown
  default_from?: unknown
  min?: unknown
  max?: unknown
  options?: unknown[]
}

interface ExpressionValidator {
  rule?: unknown
  message?: string
  severity?: string
  field?: string | null
}

/** The parts of a schema document the formula language reads. */
export interface ExpressionDocument {
  fields?: Record<string, ExpressionField | null | undefined> | null
  computed?: unknown
  validators?: unknown
}

// What a field reads as when the character has no value for it. A list is an
// empty list rather than 0, so `len(equipment)` is 0 on a new sheet instead of
// counting a zero.
const EMPTY_BY_TYPE: Record<string, ExprValue> = {
  text: '',
  textarea: '',
  select: '',
  checkbox: false,
  multiselect: [],
  list: [],
}

// The value of every field, for evaluating formulas and conditions against.
// Mirrors `_build_context` in backend/services/characters/schema/evaluation.py.
// A field with a `default_from` formula and no stored value takes the formula's
// result; presence in `data` is what marks a field as the player's, so once they
// set it their value wins and the formula stops applying. Deriving a value from
// the class or species is therefore a starting point, never a lock.
function buildContextWithin(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ExprContext {
  const fields = document?.fields || {}
  const context: ExprContext = {}
  const deferred: Record<string, ExpressionField> = {}
  for (const [name, definition] of Object.entries(fields)) {
    if (Object.prototype.hasOwnProperty.call(data || {}, name)) {
      context[name] = data![name]
      continue
    }
    if (definition?.default_from) {
      // Held back: the formula may read another field, so it cannot run until
      // every plain value is in the context.
      deferred[name] = definition
      continue
    }
    if (definition && 'default' in definition) context[name] = definition.default
    else {
      const type = definition?.type || 'text'
      context[name] = type in EMPTY_BY_TYPE ? EMPTY_BY_TYPE[type] : 0
    }
  }
  // Anything stored that the schema no longer declares still resolves, so a
  // formula referring to a since-renamed field keeps working until it is fixed.
  for (const [key, value] of Object.entries(data || {})) {
    if (!(key in context)) context[key] = value
  }

  // Seeded empty first, so a `default_from` naming another deferred field reads
  // a defined value rather than an undefined one.
  for (const [name, definition] of Object.entries(deferred)) {
    const type = definition?.type || 'text'
    if (!(name in context)) context[name] = type in EMPTY_BY_TYPE ? EMPTY_BY_TYPE[type] : 0
  }
  for (const [name, definition] of Object.entries(deferred)) {
    let derived: unknown = evaluate(definition.default_from, context)
    if (derived === null || derived === undefined || derived === '') {
      const type = definition?.type || 'text'
      derived =
        'default' in definition
          ? definition.default
          : type in EMPTY_BY_TYPE
            ? EMPTY_BY_TYPE[type]
            : 0
    }
    context[name] = derived
  }

  for (const [name, definition] of Object.entries(fields)) {
    const columns = derivedColumns(definition)
    const rows = context[name]
    if (columns.length && Array.isArray(rows)) context[name] = deriveRows(columns, rows, context)
  }
  return context
}

// A list field's columns that work out their value with `default_from`.
export function derivedColumns(definition: ExpressionField | null | undefined): DerivableColumn[] {
  if (definition?.type !== 'list' || !Array.isArray(definition.columns)) return []
  return (definition.columns as DerivableColumn[]).filter(
    (column) => column && typeof column.key === 'string' && column.default_from
  )
}

// Whether a list cell is empty, which is what "not set" means for a column:
// rows are stored with every column, a blank one as null or ''. A typed 0 is
// the player's.
export function isEmptyCell(value: unknown): boolean {
  return value === null || value === undefined || value === ''
}

// What an empty cell of a column type is stored as: an unticked box is false,
// a blank number null, anything else ''.
export function emptyCellFor(type: string | undefined): false | null | '' {
  if (type === 'checkbox') return false
  if (type === 'number') return null
  return ''
}

// Mirrors `_derive_rows` in backend/services/characters/schema/evaluation.py:
// copies of a list's rows with their empty `default_from` cells worked out,
// against the sheet's fields with the row's own columns laid over them. The
// copies only go into the context; the stored rows stay as they are, or the
// derived value would freeze the first time the row was saved.
function deriveRows(columns: DerivableColumn[], rows: unknown[], context: ExprContext): unknown[] {
  return rows.map((row) => {
    if (!row || typeof row !== 'object' || Array.isArray(row)) return row
    const stored = row as ExprContext
    const scope = { ...context, ...stored }
    const filled: ExprContext = { ...stored }
    for (const column of columns) {
      const key = column.key as string
      if (!isEmptyCell(stored[key])) continue
      let value: unknown = evaluate(column.default_from, scope, null)
      if (isEmptyCell(value)) value = column.default
      filled[key] = coerceCell(column, value)
    }
    return filled
  })
}

// Mirrors `coerce_value` for the column types a `default_from` may sit on, so a
// derived cell is clamped and typed the way a saved one would be.
function coerceCell(column: DerivableColumn, value: unknown): unknown {
  const type = column.type || 'text'
  if (type === 'number') {
    if (isEmptyCell(value)) return null
    let number = Number(value)
    if (!Number.isFinite(number)) return null
    if (typeof column.min === 'number') number = Math.max(column.min, number)
    if (typeof column.max === 'number') number = Math.min(column.max, number)
    return number
  }
  if (value === null || value === undefined) return ''
  if (type === 'select') {
    const options = (column.options || []).map((option) =>
      option && typeof option === 'object' ? (option as { value?: unknown }).value : option
    )
    return options.includes(value) ? value : ''
  }
  return String(value)
}

export const OVERRIDES_KEY = '_overrides'

// Mirrors `computed_overrides` in
// backend/services/characters/schema/evaluation.py: the player's overrides of
// computed values, limited to names the schema computes.
export function computedOverrides(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ExprContext {
  const computed = document?.computed
  const stored = data?.[OVERRIDES_KEY]
  if (!computed || typeof computed !== 'object' || !stored || typeof stored !== 'object') return {}
  return Object.fromEntries(Object.entries(stored).filter(([name]) => name in computed))
}

// An overridden value is used as-is and its formula never runs. It is in the
// context from the first pass, so everything depending on it follows.
function computeValuesWithin(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ExprContext {
  const computed = document?.computed
  if (!computed || typeof computed !== 'object') return {}

  const context = buildContext(document, data)
  const overrides = computedOverrides(document, data)

  const results: ExprContext = { ...overrides }
  Object.assign(context, overrides)
  // One budget for every pass, so a schema that never settles costs no more
  // than one that does. A formula the budget refuses on a later pass keeps the
  // value an earlier pass worked out rather than falling to its fallback.
  withEachBudget(() => {
    for (let pass = 0; pass < MAX_PASSES; pass += 1) {
      let changed = false
      for (const [name, definition] of Object.entries(computed)) {
        if (name in overrides) continue
        const formula = typeof definition === 'string' ? definition : definition?.formula
        const refused = eachWorkRefusals()
        const value = evaluate(formula, context)
        if (eachWorkRefusals() > refused && name in results) continue
        if (results[name] !== value) {
          results[name] = value
          context[name] = value
          changed = true
        }
      }
      if (!changed) break
    }
  }, true)
  return results
}

// A sentinel telling "this rule could not be evaluated" apart from "this rule
// returned something falsey" — the two must not be reported the same way.
const UNEVALUATED = Symbol('unevaluated')

/**
 * Evaluate a schema's validators, returning the ones that fired.
 *
 * A rule states what *should* be true, so a false result is the problem worth
 * reporting. A rule that cannot be evaluated is skipped rather than reported:
 * schema validation rejected unparseable rules at install, so reaching here
 * means a stored document drifted, and inventing a warning the author never
 * wrote would be worse than staying quiet.
 */
function runValidatorsWithin(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ValidatorResult[] {
  const validators = document?.validators
  if (!Array.isArray(validators) || !validators.length) return []

  const context = { ...buildContext(document, data), ...computeValues(document, data) }

  const fired: ValidatorResult[] = []
  for (const entry of validators as unknown[]) {
    if (!entry || typeof entry !== 'object') continue
    const validator = entry as ExpressionValidator
    const rule = validator.rule
    if (typeof rule !== 'string') continue
    const outcome = evaluate(rule, context, UNEVALUATED)
    if (outcome === UNEVALUATED || truthy(outcome)) continue
    fired.push({
      rule,
      message: validator.message || '',
      severity: validator.severity === 'error' ? 'error' : 'warning',
      field: validator.field ?? null,
    })
  }
  return fired
}

/**
 * Which fields a `visible_if` currently shows, keyed by field name.
 *
 * Only fields declaring one appear; anything absent is always shown. A
 * condition that cannot be evaluated shows the field, because hiding part of a
 * sheet over a broken expression loses the player access to their own data.
 */
function visibleFieldsWithin(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): Record<string, boolean> {
  const fields = document?.fields || {}
  const context = { ...buildContext(document, data), ...computeValues(document, data) }

  const result: Record<string, boolean> = {}
  for (const [name, definition] of Object.entries(fields)) {
    if (definition?.visible_if) {
      result[name] = !!evaluate(definition.visible_if, context, true)
    }
  }
  return result
}

// Every formula a sheet computation runs shares one per-row budget (see
// MAX_EACH_WORK), so each entry point opens it and the ones they call join it.
export function buildContext(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ExprContext {
  return withEachBudget(() => buildContextWithin(document, data))
}

export function computeValues(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ExprContext {
  return withEachBudget(() => computeValuesWithin(document, data))
}

export function runValidators(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): ValidatorResult[] {
  return withEachBudget(() => runValidatorsWithin(document, data))
}

export function visibleFields(
  document: ExpressionDocument | null | undefined,
  data: ExprContext | null | undefined
): Record<string, boolean> {
  return withEachBudget(() => visibleFieldsWithin(document, data))
}

// Whether one `visible_if` passes, for a layout section or a directive.
export function isVisible(condition: unknown, context: ExprContext | undefined): boolean {
  if (!condition) return true
  return !!evaluate(condition, context, true)
}
