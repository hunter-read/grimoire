import type { DragEvent } from 'react'
import type { ApiError, Schema } from '../../../api'

type WikiPage = Schema<'WikiPageListItem'>

/** Where a dragged page lands relative to the row it is dropped on. */
export type DropWhere = 'before' | 'after' | 'inside'

// Ordered list of [[audio:ID]] embed ids in a note body, used for "play all".
// No `[[` inside, as with LINK_RE in WikiMarkdown.tsx.
const AUDIO_EMBED_RE = /\[\[audio:((?:[^\]|[]|\[(?!\[))+?)(?:\|(?:[^\][]|\[(?!\[))+)?\]\]/g
export function extractAudioEmbedIds(body: string | null | undefined): string[] {
  if (!body) return []
  return Array.from(body.matchAll(AUDIO_EMBED_RE), (m) => m[1].trim()).filter(Boolean)
}

// How a failed write is reported here: the server's message, in an alert.
export const reportError = (e: unknown) => alert((e as ApiError).message)

// The pages in their current sidebar display order (depth-first, siblings by
// sort_order then title) — the basis for computing a new manual order on drop.
export const orderedSiblings = (pages: WikiPage[] | null, parentId: string | null): WikiPage[] =>
  (pages ?? [])
    .filter((p) => (p.parent_id || null) === (parentId || null))
    .sort(
      (a, b) =>
        (a.sort_order || 0) - (b.sort_order || 0) || (a.title || '').localeCompare(b.title || '')
    )

// Depth-first walk producing the full ordered id list, used as the payload for
// the reorder endpoint (sort_order is global, so we persist the whole order).
export const flattenOrder = (siblingsByParent: (parentId: string | null) => WikiPage[]) => {
  const out: string[] = []
  const walk = (parentId: string | null) => {
    for (const p of siblingsByParent(parentId)) {
      out.push(p.id)
      walk(p.id)
    }
  }
  walk(null)
  return out
}

// Classify the pointer within a row: top/bottom thirds reorder as a sibling
// before/after the target; the middle third nests under it.
export const dropZone = (e: DragEvent<HTMLDivElement>): DropWhere => {
  const r = e.currentTarget.getBoundingClientRect()
  const y = e.clientY - r.top
  if (y < r.height / 3) return 'before'
  if (y > (r.height * 2) / 3) return 'after'
  return 'inside'
}

/** The sidebar tree's shape: each page's children, and the pages at its root. */
export interface PageTree {
  childrenOf: Record<string, WikiPage[]>
  idSet: Set<string>
  roots: WikiPage[]
}

// Build the child lookup for the tree. While searching we flatten to the matching
// rows (a filtered tree would hide parents of matches), so the list stays useful.
export function buildPageTree(pages: WikiPage[]): PageTree {
  const childrenOf: Record<string, WikiPage[]> = {}
  for (const p of pages) (childrenOf[p.parent_id || '__root__'] ||= []).push(p)
  const idSet = new Set(pages.map((p) => p.id))
  // A page whose parent_id points nowhere (e.g. its parent was filtered out by
  // visibility) is treated as a root so it never disappears.
  const rootKey = (p: WikiPage) =>
    p.parent_id && idSet.has(p.parent_id) ? p.parent_id : '__root__'
  const roots = pages.filter((p) => rootKey(p) === '__root__')
  return { childrenOf, idSet, roots }
}
