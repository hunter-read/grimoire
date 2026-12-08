import { describe, it, expect, beforeEach } from 'vitest'
import { draftChanges, findSheetDraft, keepSheetDraft, sheetSaveBody } from './sheetDraft'
import type { SheetDraft } from './sheetDraft'

const KEY = 'grimoire:character-draft:u1:c1'
const stored = () => JSON.parse(localStorage.getItem(KEY) || 'null') as SheetDraft | null

beforeEach(() => localStorage.clear())

describe('sheetSaveBody', () => {
  it('leaves unset out when nothing is handed back', () => {
    expect(sheetSaveBody({ strength: 18 }, [])).toEqual({ data: { strength: 18 } })
  })

  it('sends unset when there is something to hand back', () => {
    expect(sheetSaveBody({}, ['hp'])).toEqual({ data: {}, unset: ['hp'] })
  })
})

describe('keepSheetDraft', () => {
  it('keeps the edits with when and against what they were made', () => {
    keepSheetDraft(KEY, { strength: 18 }, ['hp'], '2026-12-01T00:00:00')
    expect(stored()).toMatchObject({
      data: { strength: 18 },
      unset: ['hp'],
      updatedAt: '2026-12-01T00:00:00',
    })
    expect(typeof stored()!.savedAt).toBe('number')
  })

  it('adds to a draft already kept, the newer edits winning', () => {
    keepSheetDraft(KEY, { strength: 18, notes: 'a' }, ['hp'], 'first')
    keepSheetDraft(KEY, { strength: 20, hp: 7 }, ['notes'], 'second')
    expect(stored()).toMatchObject({
      data: { strength: 20, hp: 7 },
      unset: ['notes'],
      // The edits were first made against the sheet as it was then.
      updatedAt: 'first',
    })
  })
})

describe('draftChanges', () => {
  const draft: SheetDraft = {
    data: { strength: 18, notes: 'same' },
    unset: ['hp', 'gone'],
    savedAt: 0,
    updatedAt: null,
  }

  it('names what differs from the sheet, and what it would hand back', () => {
    expect(draftChanges(draft, { strength: 16, notes: 'same', hp: 3 })).toEqual(['strength', 'hp'])
  })
})

describe('findSheetDraft', () => {
  it('offers a draft that would change the sheet', () => {
    keepSheetDraft(KEY, { strength: 18 }, [], null)
    expect(findSheetDraft(KEY, { strength: 16 })?.data).toEqual({ strength: 18 })
    expect(stored()).not.toBeNull()
  })

  it('drops a draft the sheet already matches', () => {
    keepSheetDraft(KEY, { strength: 18 }, ['hp'], null)
    expect(findSheetDraft(KEY, { strength: 18 })).toBeNull()
    expect(stored()).toBeNull()
  })

  it('drops a draft that cannot be read', () => {
    localStorage.setItem(KEY, JSON.stringify({ data: [1, 2], unset: [] }))
    expect(findSheetDraft(KEY, {})).toBeNull()
    localStorage.setItem(KEY, JSON.stringify({ data: {} }))
    expect(findSheetDraft(KEY, {})).toBeNull()
    localStorage.setItem(KEY, 'not json')
    expect(findSheetDraft(KEY, {})).toBeNull()
    expect(localStorage.getItem(KEY)).toBeNull()
  })

  it('finds nothing when nothing was kept', () => {
    expect(findSheetDraft(KEY, { strength: 1 })).toBeNull()
  })
})
