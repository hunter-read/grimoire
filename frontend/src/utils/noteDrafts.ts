/**
 * Unsaved work kept in this browser, so a lost connection, a closed tab or a
 * stray click doesn't lose it: campaign notes (issue #1046), and a character
 * sheet's last edits when they could not be saved as the sheet closed.
 *
 * Stored under the signed-in user's id, and emptied when they sign out. A
 * session that merely expired keeps them: that is when they are needed.
 */
const PREFIX = 'grimoire:note-draft'
const CHARACTER_PREFIX = 'grimoire:character-draft'

/**
 * `pageId` is null for pages that have never been saved. There can be several of
 * those, so each adds a slot of its own (`newDraftSlot`) to this key.
 */
export const draftKey = (
  userId: string | null | undefined,
  campaignId: string,
  pageId: string | null
) => `${PREFIX}:${userId ?? ''}:${campaignId}:${pageId ?? 'new'}`

/** Where a character sheet's unsaved edits are kept: one draft per character. */
export const characterDraftKey = (userId: string | null | undefined, characterId: string) =>
  `${CHARACTER_PREFIX}:${userId ?? ''}:${characterId}`

// Not crypto.randomUUID: a server on plain http isn't a secure context.
export const newDraftSlot = () =>
  `:${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`

// Drafts an editor in this tab is still looking after: open on it, or closed
// but with its last save on the way. Offering one back would save it twice.
const held = new Map<string, number>()

/** Claim a draft for an open editor. Call the result to let it go. */
export function holdDraft(key: string): () => void {
  held.set(key, (held.get(key) ?? 0) + 1)
  return () => {
    const left = (held.get(key) ?? 1) - 1
    if (left) held.set(key, left)
    else held.delete(key)
  }
}

/** The stored key of a draft to offer back for `key`, if there is one. */
export function findDraft(key: string): string | null {
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i)
      if (k && (k === key || k.startsWith(`${key}:`)) && !held.has(k)) return k
    }
  } catch {}
  return null
}

export function readDraft<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : null
  } catch {
    return null
  }
}

/** Whether there is a draft to offer back, without parsing it. */
export const hasDraft = (key: string): boolean => findDraft(key) !== null

/** False when the browser wouldn't keep it (storage full, or blocked). */
export function writeDraft(key: string, draft: unknown): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(draft))
    return true
  } catch {
    return false
  }
}

export function clearDraft(key: string): void {
  try {
    localStorage.removeItem(key)
  } catch {}
}

// How many times every draft has been forgotten here: once per sign-out. A
// save that fails after one is for someone no longer here, and keeps nothing.
// The stamp carries a sign-out in another tab to this one.
let forgotten = 0
const FORGOTTEN_STAMP = 'grimoire:drafts-forgotten'

/** Every draft forgotten so far: `here` by this tab, `anywhere` by the last tab to. */
export interface DraftsForgotten {
  here: number
  anywhere: string | null
}

/** Compare two readings to tell whether every draft was forgotten in between. */
export function draftsForgotten(): DraftsForgotten {
  let stamp: string | null = null
  try {
    stamp = localStorage.getItem(FORGOTTEN_STAMP)
  } catch {}
  return { here: forgotten, anywhere: stamp }
}

/** Forget every draft kept in this browser. */
export function clearAllDrafts(): void {
  forgotten += 1
  try {
    localStorage.setItem(FORGOTTEN_STAMP, `${Date.now()}${newDraftSlot()}`)
  } catch {}
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i)
      if (k?.startsWith(`${PREFIX}:`) || k?.startsWith(`${CHARACTER_PREFIX}:`)) keys.push(k)
    }
    keys.forEach((k) => localStorage.removeItem(k))
  } catch {}
}
