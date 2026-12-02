// A content_list's rows as the sheet reads them.
//
// Every place that reads or starts one row of a content_list builds it here, so
// they all see the same `row`: a <g-repeat> over the list, a per-entry field's
// `visible_if` and `disabled_if`, an action's `each` step, and the per-entry
// `default_from` worked out when an entry is added - by the catalog browser, a
// freeform entry, a prompt's pick or a grant.
//
// The row is the catalog entry with the character's per-entry values on top (a
// freeform entry as written, `_inline` included), its id as `_ref`, and then
// the list's `row_computed` values, worked out in order.

import { evaluate, isVisible } from './expressions'
import type { ExprContext } from './expressions'

type Values = Record<string, unknown>

/** A per-entry field, as far as its row's formulas go. */
export interface PerEntryField {
  type?: string
  default?: unknown
  default_from?: unknown
  visible_if?: unknown
  disabled_if?: unknown
}

/** The parts of a content_list definition its rows read. */
export interface EntryListDefinition {
  type?: string
  per_entry_fields?: Record<string, PerEntryField> | null
  row_computed?: unknown
}

/** The sheet as formulas read it, or a way to work it out only when needed. */
export type SheetValues = ExprContext | (() => ExprContext)

function isRow(value: unknown): value is Values {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

/**
 * The catalog entry a stored row stands for: a freeform entry is its own, a
 * reference's is looked up. Undefined when the catalog does not hold it - not
 * installed, or not fetched yet.
 */
export function entryOf(item: unknown, entries: unknown): Values | undefined {
  if (!isRow(item)) return undefined
  if (item._inline) return item
  const table = isRow(entries) ? entries : {}
  const entry = table[String(item._ref)]
  return isRow(entry) ? entry : undefined
}

/**
 * One row of a content_list as `row` reads it, or null for anything that is
 * not a row. A reference whose entry is not to hand reads as its per-entry
 * values and id alone, so a condition on what the player set still holds.
 *
 * @param definition the content_list field, for its `row_computed`
 * @param item       the stored row: `{_ref, _source, _per}` or a freeform entry
 * @param context    the sheet as formulas read it, beside which the row's
 *                   computed values are worked out
 * @param entries    the resolved catalog entries; the context's own by default
 */
export function entryRow(
  definition: EntryListDefinition | null | undefined,
  item: unknown,
  context: ExprContext | null | undefined,
  entries: unknown = context?._entries
): Values | null {
  if (!isRow(item)) return null
  const per = isRow(item._per) ? item._per : {}
  let row: Values
  if (item._inline) {
    row = { ...item, ...per }
  } else {
    row = { ...(entryOf(item, entries) || {}), ...per }
    if (item._ref !== undefined && item._ref !== null) row._ref = String(item._ref)
  }
  return withRowComputed(definition, row, context)
}

/**
 * A content_list's `row_computed`: name -> formula, worked out for a row in the
 * order declared, with the row as `row` beside the sheet's names, so a later
 * value reads an earlier one. A formula that cannot be worked out gives null.
 */
export function withRowComputed(
  definition: EntryListDefinition | null | undefined,
  row: Values,
  context: ExprContext | null | undefined
): Values {
  const formulas = definition?.row_computed
  if (!isRow(formulas)) return row
  const result: Values = { ...row }
  const scope: ExprContext = { ...(context || {}), row: result }
  for (const [name, formula] of Object.entries(formulas)) {
    const source = isRow(formula) ? formula.formula : formula
    result[name] = typeof source === 'string' ? evaluate<null>(source, scope, null) : null
  }
  return result
}

/**
 * Whether a per-entry field is drawn on a row, and whether it is read-only
 * there. Both read the row as `row` beside the sheet. A broken `visible_if`
 * shows the field and a broken `disabled_if` leaves it editable, as a field's
 * own condition does: losing access to your own data is the worse failure.
 */
export function perEntryState(
  field: PerEntryField | null | undefined,
  row: Values | null,
  context: ExprContext | null | undefined
): { shown: boolean; locked: boolean } {
  if (!field?.visible_if && !field?.disabled_if) return { shown: true, locked: false }
  const scope: ExprContext = { ...(context || {}), row: row || {} }
  return {
    shown: isVisible(field.visible_if, scope),
    locked: !!field.disabled_if && !!evaluate(field.disabled_if, scope, false),
  }
}

/**
 * A row being added to a content_list, with its per-entry fields started: each
 * one it does not set already takes its `default`, then its `default_from`,
 * worked out once with the added entry as `row` beside the sheet. An empty or
 * failed result leaves the `default`. For a per-entry content_ref a text
 * result is the id of the entry to pick.
 *
 * @param item    the row as it would be added
 * @param entry   the catalog entry it stands for, when the caller has it - a
 *                fresh pick is not in the sheet's entries yet
 * @param context the sheet, read only when a `default_from` needs it
 */
export function startEntryRow(
  definition: EntryListDefinition | null | undefined,
  item: Values,
  entry: Values | null | undefined,
  context: SheetValues
): Values {
  const fields = definition?.per_entry_fields
  if (!isRow(fields)) return item
  const given = isRow(item._per) ? item._per : {}
  const per: Values = {}
  const deriving: [string, PerEntryField][] = []
  for (const [key, field] of Object.entries(fields)) {
    if (!isRow(field) || Object.prototype.hasOwnProperty.call(given, key)) continue
    if (field.default !== undefined) per[key] = field.default
    if (field.default_from) deriving.push([key, field])
  }
  if (deriving.length) {
    const sheet = typeof context === 'function' ? context() : context
    const table = entry && !item._inline ? { [String(item._ref)]: entry } : sheet?._entries
    const row = entryRow(definition, { ...item, _per: { ...per, ...given } }, sheet, table) || {}
    const scope: ExprContext = { ...(sheet || {}), row }
    for (const [key, field] of deriving) {
      const value = startingValue(field, evaluate<null>(field.default_from, scope, null))
      if (value !== undefined) per[key] = value
    }
  }
  if (!Object.keys(per).length) return item
  return { ...item, _per: { ...per, ...given } }
}

// A worked-out starting value as its field stores it, or undefined to leave
// the field to its `default`.
function startingValue(field: PerEntryField, value: unknown): unknown {
  if (value === null || value === undefined || value === '') return undefined
  switch (field.type) {
    case 'number': {
      const number = Number(value)
      return Number.isFinite(number) ? number : undefined
    }
    case 'checkbox':
      return Boolean(value)
    case 'content_ref':
      if (typeof value === 'string') return value.trim() ? { _ref: value.trim() } : undefined
      if (!isRow(value) || typeof value._ref !== 'string' || !value._ref) return undefined
      // An entry answer carries the entry's properties too; the row keeps the reference.
      return typeof value._source === 'string' && value._source
        ? { _ref: value._ref, _source: value._source }
        : { _ref: value._ref }
    default:
      return typeof value === 'object' ? undefined : String(value)
  }
}
