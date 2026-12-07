// The closed table of functions a formula may call: plain functions, the list
// functions that read a column out of a `list` field's rows, and the catalog
// functions that read a picked entry's own properties. The per-row forms
// (`sum_each` and the rest) are not here: their arguments are evaluated per
// row, so they live in each.ts and evaluator.ts.
//
// Mirrors backend/services/characters/expressions/functions.py. Keep the two in step:
// a change here almost always needs the same change there.

import { equal, toNumber, truthy } from './values'
import type { ExprValue, Row } from './values'

type ExprFunction = (...args: ExprValue[]) => ExprValue

export const FUNCTIONS = {
  floor: (v: ExprValue) => Math.floor(toNumber(v)),
  ceil: (v: ExprValue) => Math.ceil(toNumber(v)),
  round: (v: ExprValue, digits: ExprValue = 0) => {
    const places = toNumber(digits)
    const factor = 10 ** places
    const result = Math.round(toNumber(v) * factor) / factor
    return places === 0 ? Math.round(toNumber(v)) : result
  },
  abs: (v: ExprValue) => Math.abs(toNumber(v)),
  // min/max accept both min(a, b, c) and min(list): `column(equipment, 'qty')`
  // yields a list, and max(column(...)) should give the largest quantity rather
  // than the number of rows.
  min: (...args: ExprValue[]) => {
    const flat = flatten(args)
    return flat.length ? Math.min(...flat.map(toNumber)) : 0
  },
  max: (...args: ExprValue[]) => {
    const flat = flatten(args)
    return flat.length ? Math.max(...flat.map(toNumber)) : 0
  },
  sum: (...args: ExprValue[]) =>
    args.reduce<number>(
      (total, v) =>
        total + (Array.isArray(v) ? v.reduce<number>((a, b) => a + toNumber(b), 0) : toNumber(v)),
      0
    ),
  len: (v: ExprValue) => {
    if (Array.isArray(v) || typeof v === 'string') return v.length
    if (v && typeof v === 'object') return Object.keys(v).length
    return 0
  },
  if: (condition: ExprValue, whenTrue: ExprValue, whenFalse: ExprValue) =>
    truthy(condition) ? whenTrue : whenFalse,
  clamp: (v: ExprValue, low: ExprValue, high: ExprValue) =>
    Math.max(toNumber(low), Math.min(toNumber(high), toNumber(v))),
  // How a character sheet prints a modifier: +3, -1, +0.
  signed: (v: ExprValue) => {
    const number = toNumber(v)
    return number >= 0 ? `+${number}` : String(number)
  },

  // Join values as text: concat(level, 'd', ref(klass, 'hit_die')) is "5d8".
  // `+` stays arithmetic; building a string is this function's job alone.
  // Capped to match the server, which is the authority on stored values.
  concat: (...values: ExprValue[]) =>
    values
      .filter((value) => value !== null && value !== undefined && value !== false)
      .map((value) => String(value))
      .join('')
      .slice(0, 1000),

  // --- list functions -----------------------------------------------------
  // A `list` field is a list of row objects, so these read a column out of
  // every row. The column name arrives as a *string* — count_where(equipment,
  // 'equipped', true) — because a bare name would resolve against the
  // character before the function ever saw it.
  count_where: (rows: ExprValue, column: ExprValue, expected: ExprValue = true) =>
    listRows(rows).filter((row) => equal(row[String(column)], expected)).length,

  sum_where: (
    rows: ExprValue,
    column: ExprValue,
    where: ExprValue = null,
    expected: ExprValue = true
  ) => {
    const key = String(column)
    const filterKey = where === null || where === undefined ? null : String(where)
    return listRows(rows).reduce<number>((total, row) => {
      if (filterKey !== null && !equal(row[filterKey], expected)) return total
      return total + toNumber(row[key])
    }, 0)
  },

  any_where: (rows: ExprValue, column: ExprValue, expected: ExprValue = true) =>
    listRows(rows).some((row) => equal(row[String(column)], expected)),

  // Every value of one column, for passing to sum()/min()/max().
  column: (rows: ExprValue, column: ExprValue) => listRows(rows).map((row) => row[String(column)]),

  // --- catalog functions --------------------------------------------------
  // A content_ref/content_list value is a reference — {_ref, _source, _per} —
  // not a copy of the entry. Reading an entry's own properties needs the
  // resolved entry, which arrives in the context as `_entries` and is passed to
  // these behind the scenes, so an author writes `ref(klass, 'hit_die')`.

  // Missing reads as '' rather than 0, for an unpicked reference and for a
  // property the entry lacks alike. '' coerces to 0 in arithmetic, so a sum is
  // unaffected, while `ref(klass, 'x') != ''` answers correctly — a 0 default
  // made every empty reference compare as a non-empty string.
  ref: (value: ExprValue, prop: ExprValue, entries: ExprValue) => {
    const found = resolveRefs(value, entries)
    if (!found.length) return ''
    return found[0][String(prop)] ?? ''
  },

  sum_refs: (value: ExprValue, prop: ExprValue, entries: ExprValue) =>
    resolveRefs(value, entries).reduce<number>(
      (total, entry) => total + toNumber(entry[String(prop)]),
      0
    ),

  has_ref: (value: ExprValue, entryId: ExprValue) => {
    const items = Array.isArray(value) ? value : [value]
    const wanted = String(entryId).trim().toLowerCase()
    return items.some(
      (item) =>
        item &&
        typeof item === 'object' &&
        String((item as Row)._ref ?? '')
          .trim()
          .toLowerCase() === wanted
    )
  },

  count_refs: (
    value: ExprValue,
    prop: ExprValue = null,
    expected: ExprValue = true,
    entries: ExprValue = undefined
  ) => {
    if (prop === null || prop === undefined) {
      const items = Array.isArray(value) ? value : []
      return items.filter((item) => item && typeof item === 'object').length
    }
    const key = String(prop)
    return resolveRefs(value, entries).filter((entry) => equal(entry[key], expected)).length
  },

  // Total of a column times each row's quantity - carried weight, cargo mass.
  // Reads a `list` field's rows, or the entries a `content_list` picks with the
  // character's per-entry quantity on top. A blank quantity counts once, since
  // an item listed without a count is one item; a quantity of 0 counts as none.
  sum_qty: (
    value: ExprValue,
    column: ExprValue,
    qty: ExprValue = 'qty',
    entries: ExprValue = undefined
  ) => {
    const key = String(column)
    const qtyKey = String(qty)
    let rows: ExprValue[] = Array.isArray(value) ? value : []
    if (
      rows.some((row) => row && typeof row === 'object' && ('_ref' in row || (row as Row)._inline))
    ) {
      rows = resolveRefs(rows, entries)
    }
    return listRows(rows).reduce<number>((total, row) => {
      const count = row[qtyKey]
      const multiplier =
        count === null || count === undefined || String(count).trim() === '' ? 1 : toNumber(count)
      return total + toNumber(row[key]) * multiplier
    }, 0)
  },

  // Whether a multiselect (or any list) holds a value, or text contains it.
  contains: (haystack: ExprValue, needle: ExprValue) => {
    if (Array.isArray(haystack)) return haystack.some((item) => equal(item, needle))
    if (typeof haystack === 'string') {
      return haystack.toLowerCase().includes(String(needle).trim().toLowerCase())
    }
    return false
  },

  // One item of a list by position: at(classes, 0), at(levels, -1, 'die').
  // Counts from 0, a negative index from the end. A third argument reads that
  // property - a list row's column, or a picked entry's own property with the
  // character's per-entry notes on top, as ref() reads it. Without one the item
  // itself comes back, so ref(at(classes, 0), 'hit_die') works too. Out of
  // range, a non-list or a missing property reads as '', like ref().
  at: (
    value: ExprValue,
    index: ExprValue,
    prop: ExprValue = null,
    entries: ExprValue = undefined
  ) => {
    // No index: the server's call fails for want of one, which reads as 0.
    if (index === undefined) return 0
    if (!Array.isArray(value)) return ''
    let position = Math.floor(toNumber(index))
    if (position < 0) position += value.length
    if (position < 0 || position >= value.length) return ''
    let item = value[position]
    if (prop === null || prop === undefined) return item ?? ''
    if (!item || typeof item !== 'object' || Array.isArray(item)) return ''
    if ('_ref' in item || (item as Row)._inline) {
      const found = resolveRefs(item, entries)
      if (!found.length) return ''
      item = found[0]
    }
    // Own properties only, as lookup() reads: `constructor` is not a column.
    const key = String(prop)
    return Object.prototype.hasOwnProperty.call(item, key) ? ((item as Row)[key] ?? '') : ''
  },
}

export type FunctionName = keyof typeof FUNCTIONS

// The same table, seen as what the walker calls: every function takes values
// and returns one.
export const CALLABLE: Record<FunctionName, ExprFunction> = FUNCTIONS

function flatten(values: ExprValue[]): ExprValue[] {
  const flat: ExprValue[] = []
  for (const value of values) {
    if (Array.isArray(value)) flat.push(...value)
    else flat.push(value)
  }
  return flat
}

// Every entry a reference or list of references points at. An `_inline` entry
// carries its own values and resolves to itself; a reference resolves through
// the table, with the character's own per-entry notes layered on top so
// `count_refs(spells, 'prepared')` reads what the player set.
// Functions that read resolved catalog entries, and the position the entry
// table occupies in each one's parameter list.
export const ENTRY_AWARE: Partial<Record<FunctionName, number>> = {
  ref: 3,
  sum_refs: 3,
  count_refs: 4,
  sum_qty: 4,
  at: 4,
}

// `withRef` keeps a picked entry's id on its row as `_ref`, for the forms that
// read one row at a time: `count_each(spells, row._ref == 'shield')`.
export function resolveRefs(value: ExprValue, entries: ExprValue, withRef = false): Row[] {
  const items = Array.isArray(value) ? value : [value]
  const table = (entries && typeof entries === 'object' ? entries : {}) as Row
  const out: Row[] = []
  for (const rawItem of items) {
    if (!rawItem || typeof rawItem !== 'object') continue
    const item = rawItem as Row
    if (item._inline) {
      // A freeform entry's per-entry notes count as much as a picked one's - a
      // custom item's quantity, a homebrew spell marked prepared.
      out.push({ ...item, ...((item._per || {}) as Row) })
      continue
    }
    const entry = table[String(item._ref)]
    if (entry && typeof entry === 'object') {
      const row: Row = { ...(entry as Row), ...((item._per || {}) as Row) }
      if (withRef) row._ref = String(item._ref)
      out.push(row)
    }
  }
  return out
}

export function listRows(value: ExprValue): Row[] {
  if (!Array.isArray(value)) return []
  return value.filter((row): row is Row => !!row && typeof row === 'object' && !Array.isArray(row))
}
