import type { Dispatch, SetStateAction } from 'react'
import type { Schema } from '../../api'
import { CATEGORY_ORDER } from '../../constants'
import type { PagedLists } from '../../hooks/usePagedLists'
import { nodeKey, orderedNodeEntries, type ShelfNode, type ShelfOrderOptions } from './shelfTree'

/**
 * Pure helpers and shared types for SystemDetailView and the hooks and
 * components split out of it.
 */

type Book = Schema<'BookOut'>

export interface BookFilter {
  sort: string
  order: string
  filters: { tags?: unknown; favorites?: boolean; [key: string]: unknown }
}

export type SetState<T> = Dispatch<SetStateAction<T>>

export const DEFAULT_BOOK_FILTER: BookFilter = { sort: 'title', order: 'asc', filters: {} }

export const foldersToTags = (r: unknown) => {
  const map: Record<string, string[]> = {}
  for (const f of (r as { folders?: { path: string; tags?: string[] }[] })?.folders || [])
    map[f.path] = f.tags || []
  return map
}

// Category render order (built-ins first, then any custom categories).
export const orderedCategoryKeys = (shelf: Record<string, ShelfNode>): string[] => {
  const allCatKeys = Object.keys(shelf)
  return [
    ...CATEGORY_ORDER,
    ...allCatKeys.filter((c) => !CATEGORY_ORDER.includes(c)).sort(),
  ].filter((cat) => shelf[cat])
}

// Loaded books in on-screen order, for shift-range selection: grouped → by
// category, walking each node as it is drawn; flat → the single sorted list.
// Only books that have loaded can fall inside a range.
export const nodeBooks = (
  node: ShelfNode,
  pages: Pick<PagedLists<Book>, 'get'>,
  folderOrder: ShelfOrderOptions
): Book[] => {
  const list = pages.get(nodeKey(node.category, node.path))
  const books = list ? list.items : []
  const hasMore = node.direct > 0 && (!list || list.hasMore)
  const entries = orderedNodeEntries(node, books, { ...folderOrder, hasMore }) as {
    type: string
    book?: Book
    node?: ShelfNode
  }[]
  return entries.flatMap((entry) =>
    entry.type === 'book'
      ? [entry.book as Book]
      : nodeBooks(entry.node as ShelfNode, pages, folderOrder)
  )
}

// An edit can move a book to another category or reorder it; the shelf is
// grouped and sorted by the server, so those are reloaded rather than patched.
export const movesBook = (before: Book | undefined, after: Partial<Book>) =>
  !!before &&
  Object.keys(after).some(
    (k) =>
      ['category', 'title', 'year', 'page_count', 'product_code'].includes(k) &&
      after[k as keyof Book] !== before[k as keyof Book]
  )
