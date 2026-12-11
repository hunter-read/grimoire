/** Arithmetic for a stepped number field: what it holds, and its bounds. */

/** A stored value as a number, or null for an empty or unreadable one. */
export function numberOf(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value !== 'string' || value.trim() === '') return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

/** `value` held to the field's bounds. */
export function clampTo(value: number, min?: number, max?: number): number {
  if (typeof min === 'number' && value < min) return min
  if (typeof max === 'number' && value > max) return max
  return value
}
