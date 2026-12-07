// How the formula language reads values: the error it throws, the value
// types, and coercion, truthiness and equality. Every other module in this
// engine builds on this one.
//
// Mirrors backend/services/characters/expressions/values.py. Keep the two in step:
// a change here almost always needs the same change there.

export class ExpressionError extends Error {}

/**
 * A value a formula reads or produces. Sheet data is JSON, so this is JSON
 * plus `undefined` (a missing argument).
 */
export type ExprValue =
  number | string | boolean | null | undefined | ExprValue[] | { [key: string]: ExprValue }

/** One row of a `list` field, or one resolved catalog entry. */
export type Row = { [key: string]: ExprValue }

/** The values a formula's names resolve against, keyed by field name. */
export type ExprContext = Record<string, unknown>

// The largest magnitude any step may produce. A sheet's numbers are scores,
// weights and coin counts; this keeps every result exact in a float and in
// JSON. Past it a formula gives its fallback, as on the server.
export const MAX_MAGNITUDE = 10 ** 15

// The longest number accepted, in characters: a literal in a formula, or text
// read as a number.
export const MAX_NUMBER_LENGTH = 32

// The one spelling text may take to read as a number: a plain decimal with an
// optional sign and fraction - `12`, `-3`, `+4`, `2.5`, `.5`, `5.`. No
// exponents, hex or `_` separators: `Number()` and the server's `int()` each
// accept some of those and refuse others, and the two engines must read the
// same text as the same number.
const NUMBER_TEXT = /^[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)$/

// --- values ---------------------------------------------------------------
// A sheet is edited in place and routinely half-filled, so every nonsense state
// reads as 0 rather than throwing. A sheet that shows "0" while you fill it in
// is far more useful than one that refuses to draw.

export function toNumber(value: unknown): number {
  if (value === true) return 1
  if (value === false) return 0
  if (typeof value === 'number') return Number.isFinite(value) ? value : 0
  if (typeof value === 'string') {
    const text = value.trim()
    if (text.length > MAX_NUMBER_LENGTH || !NUMBER_TEXT.test(text)) return 0
    return Number(text)
  }
  if (Array.isArray(value)) return value.length
  if (value && typeof value === 'object') return Object.keys(value).length
  return 0
}

/**
 * A value as text, spelled the same way by both engines. Used wherever a value
 * turns into text: concat(), signed(), comparing with text, and a column or
 * property name. A number prints as String() prints it, booleans in lower
 * case, a missing value as nothing, a list as its items joined with ", ", and a
 * reference (an object) as nothing, since it has no text of its own.
 */
export function toText(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (Array.isArray(value)) return value.map(toText).join(', ')
  if (typeof value === 'object') return ''
  return String(value)
}

/** `value`, unless it is a number past MAX_MAGNITUDE or not finite. */
export function bounded<T>(value: T): T {
  if (typeof value !== 'number') return value
  if (!Number.isFinite(value)) throw new ExpressionError('Result is not a finite number')
  if (Math.abs(value) > MAX_MAGNITUDE) throw new ExpressionError('Result is too large')
  return value
}

export function truthy(value: unknown): boolean {
  if (typeof value === 'string') {
    const text = value.trim()
    return !!text && text !== '0' && text !== 'false' && text !== 'False'
  }
  if (Array.isArray(value)) return value.length > 0
  if (value && typeof value === 'object') return Object.keys(value).length > 0
  return !!toNumber(value)
}

export function equal(left: ExprValue, right: ExprValue): boolean {
  const container = (value: ExprValue) => value !== null && typeof value === 'object'
  if (container(left) || container(right)) {
    // A list or a reference is never equal to text: spelling one out to compare
    // would cost its whole size, and the two evaluators spell it differently.
    // Two of them compare by length, as numbers do.
    if (typeof left === 'string' || typeof right === 'string') return false
  }
  if (typeof left === 'string' || typeof right === 'string') {
    return toText(left).trim().toLowerCase() === toText(right).trim().toLowerCase()
  }
  return toNumber(left) === toNumber(right)
}
