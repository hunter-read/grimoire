import { clearDraft, readDraft, writeDraft } from '../../utils/noteDrafts'

type Values = Record<string, unknown>

/**
 * A sheet's edits that could not be saved as the sheet closed. By then the
 * view is gone and nothing can show the failure, so they are kept in this
 * browser and offered back the next time the sheet opens.
 */
export interface SheetDraft {
  /** Values to set. */
  data: Values
  /** Fields to hand back to their automatic value. */
  unset: string[]
  /** When it was kept, in milliseconds since the epoch. */
  savedAt: number
  /**
   * The character's `updated_at` when these edits were made. The server
   * holding a different one means the sheet was saved since.
   */
  updatedAt: string | null
}

/**
 * The body of a sheet save, the one shape every save sends: `unset` only when
 * there is something to hand back.
 */
export function sheetSaveBody(data: Values, unset: string[]): { data: Values; unset?: string[] } {
  return { data, ...(unset.length ? { unset } : {}) }
}

/**
 * Keep edits that failed to save. A draft already kept for the sheet - an
 * earlier close that failed too - is added to, the newer edits winning.
 */
export function keepSheetDraft(
  key: string,
  data: Values,
  unset: string[],
  updatedAt: string | null
): void {
  const before = readSheetDraft(key)
  const merged: Values = { ...(before?.data ?? {}), ...data }
  for (const name of unset) delete merged[name]
  const handedBack = new Set([...(before?.unset ?? []).filter((name) => !(name in data)), ...unset])
  writeDraft(key, {
    data: merged,
    unset: [...handedBack],
    savedAt: Date.now(),
    // The oldest: the edits were all made against the sheet as it was then.
    updatedAt: before ? before.updatedAt : updatedAt,
  } satisfies SheetDraft)
}

function readSheetDraft(key: string): SheetDraft | null {
  const draft = readDraft<SheetDraft>(key)
  if (
    !draft ||
    typeof draft !== 'object' ||
    !draft.data ||
    typeof draft.data !== 'object' ||
    Array.isArray(draft.data) ||
    !Array.isArray(draft.unset)
  ) {
    return null
  }
  return draft
}

/** The fields a draft would change on a sheet holding `current`. */
export function draftChanges(draft: SheetDraft, current: Values): string[] {
  const changed = Object.keys(draft.data).filter(
    (name) => JSON.stringify(draft.data[name]) !== JSON.stringify(current[name])
  )
  const handedBack = draft.unset.filter((name) => name in current && !changed.includes(name))
  return [...changed, ...handedBack]
}

/**
 * The draft to offer back for a sheet holding `current`, if there is one. One
 * that can't be read, or that the sheet already matches - the save got through
 * after all - is dropped.
 */
export function findSheetDraft(key: string, current: Values): SheetDraft | null {
  const draft = readSheetDraft(key)
  if (draft && draftChanges(draft, current).length) return draft
  clearDraft(key)
  return null
}
