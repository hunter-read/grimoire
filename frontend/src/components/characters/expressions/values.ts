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
    if (!text) return 0
    const parsed = Number(text)
    return Number.isFinite(parsed) ? parsed : 0
  }
  if (Array.isArray(value)) return value.length
  if (value && typeof value === 'object') return Object.keys(value).length
  return 0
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
    return String(left).trim().toLowerCase() === String(right).trim().toLowerCase()
  }
  return toNumber(left) === toNumber(right)
}
