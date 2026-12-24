import { useMemo } from 'react'
import { buildContext, computeValues } from './expressions'
import type { SheetDocument } from './LayoutRenderer'

type Values = Record<string, unknown>

export interface SheetValues {
  /** The stored values, with the resolved entries as `_entries`. */
  withEntries: Values
  /** The sheet's calculated values. */
  computed: Values
  /** Both together, with defaults applied: what a condition reads. */
  context: Values
}

/**
 * A character's values as its sheet's formulas and conditions read them.
 *
 * Entries ride in the evaluation context so `sum_refs(spells, 'level')` can
 * read a referenced entry's own properties, and `visible_if` is evaluated
 * against fields and computed values together, so a block can hinge on a
 * derived number.
 */
export default function useSheetValues(
  document: SheetDocument | null | undefined,
  data: Values | undefined,
  entries: Record<string, unknown>
): SheetValues {
  const withEntries = useMemo<Values>(
    () => (Object.keys(entries).length ? { ...(data || {}), _entries: entries } : data || {}),
    [data, entries]
  )
  const computed = useMemo<Values>(
    () => computeValues(document, withEntries),
    [document, withEntries]
  )
  const context = useMemo<Values>(
    () => ({ ...buildContext(document, withEntries), ...computed }),
    [document, withEntries, computed]
  )
  return { withEntries, computed, context }
}
