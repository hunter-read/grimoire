import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import {
  characterDraftKey,
  clearAllDrafts,
  draftsForgotten,
  clearDraft,
  draftKey,
  findDraft,
  hasDraft,
  holdDraft,
  newDraftSlot,
  readDraft,
  writeDraft,
} from './noteDrafts'

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

describe('noteDrafts', () => {
  it('keeps a draft per user, campaign and page', () => {
    const key = draftKey('u1', 'c1', 'p1')
    expect(writeDraft(key, { a: 1 })).toBe(true)
    expect(readDraft(key)).toEqual({ a: 1 })
    expect(hasDraft(key)).toBe(true)
    expect(hasDraft(draftKey('u2', 'c1', 'p1'))).toBe(false)
    expect(hasDraft(draftKey('u1', 'c1', null))).toBe(false)
    clearDraft(key)
    expect(readDraft(key)).toBeNull()
  })

  it('forgets every draft, and nothing else', () => {
    writeDraft(draftKey('u1', 'c1', 'p1'), {})
    writeDraft(draftKey('u2', 'c2', null), {})
    writeDraft(characterDraftKey('u1', 'ch1'), {})
    localStorage.setItem('grimoire:other', '1')
    clearAllDrafts()
    // Besides the stamp other tabs read to see it happened.
    expect(localStorage.length).toBe(2)
    expect(localStorage.getItem('grimoire:other')).toBe('1')
    expect(localStorage.getItem('grimoire:drafts-forgotten')).not.toBeNull()
  })

  it('tells when every draft has been forgotten, in this tab or another', () => {
    const before = draftsForgotten()
    expect(draftsForgotten()).toEqual(before)
    clearAllDrafts()
    const after = draftsForgotten()
    expect(after.here).toBe(before.here + 1)
    expect(after.anywhere).not.toBe(before.anywhere)
    // Another tab signing out leaves only its stamp here.
    localStorage.setItem('grimoire:drafts-forgotten', 'elsewhere')
    expect(draftsForgotten()).toEqual({ here: after.here, anywhere: 'elsewhere' })
  })

  it("keeps one character sheet's draft per user and character", () => {
    expect(characterDraftKey('u1', 'ch1')).not.toBe(characterDraftKey('u2', 'ch1'))
    expect(characterDraftKey('u1', 'ch1')).not.toBe(characterDraftKey('u1', 'ch2'))
    expect(characterDraftKey(null, 'ch1')).toBe('grimoire:character-draft::ch1')
  })

  it('passes over a draft while an editor holds it', () => {
    const key = draftKey('u1', 'c1', null)
    const [a, b] = [key + newDraftSlot(), key + newDraftSlot()]
    writeDraft(a, {})
    writeDraft(b, {})
    const release = [holdDraft(a), holdDraft(a)]
    expect(findDraft(key)).toBe(b)
    release[0]()
    expect(findDraft(key)).toBe(b)
    clearDraft(b)
    expect(findDraft(key)).toBeNull()
    release[1]()
    expect(findDraft(key)).toBe(a)
  })

  it('reads a damaged draft as none', () => {
    localStorage.setItem('k', '{nope')
    expect(readDraft('k')).toBeNull()
  })

  it('reports a browser that will not keep one', () => {
    vi.spyOn(localStorage, 'setItem').mockImplementation(() => {
      throw new Error('full')
    })
    expect(writeDraft('k', {})).toBe(false)
  })
})
