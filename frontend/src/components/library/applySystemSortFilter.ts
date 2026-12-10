// Client-side sort/filter for the systems list, matching the backend keys
// (name | book_count | page_count | year) and filters (genre, family, dice,
// explicit, tags, favorites).
//
// `dice` is a single-select like genre and family — it takes one value (or a
// presence sentinel), not a list. `tags` is the grouped AND/OR expression from
// ./tagQuery.

import { firstValue, matchSpecial } from './specialFilters'
import { matchesTagQuery } from './tagQuery'
import type { SortFilterState } from './FilterModal'

/**
 * The fields of a system row the filter and sort read. A type alias (not an
 * interface) so a plain record can be compared with it too.
 */
export type SortableSystem = {
  id: string
  name: string
  is_explicit?: boolean | null
  genres?: readonly string[] | null
  system_family?: string | null
  parent_system?: string | null
  edition?: string | null
  dice_materials?: readonly string[] | null
  tags?: readonly string[] | null
  book_count?: number | null
  total_page_count?: number | null
  // A collection's totals with its nested systems' books included (issue
  // #1079); the same as the two above for a system holding no others.
  collection_book_count?: number | null
  collection_page_count?: number | null
  year?: number | null
}

type SystemCompare = (a: SortableSystem, b: SortableSystem) => number

const matchValue = (field: unknown, wanted: unknown): boolean => {
  const w = String(wanted).toLowerCase()
  if (Array.isArray(field)) return field.some((v) => String(v).toLowerCase() === w)
  return String(field || '').toLowerCase() === w
}

// `has` also handles the special "no value" / "any value" sentinels.
const has = (field: unknown, wanted: unknown): boolean => {
  if (!wanted) return true
  return matchSpecial(field, wanted, matchValue)
}

/**
 * Filter + sort systems.
 * @param systems array of system rows
 * @param state { sort, order, filters }
 * @param opts { isFavorite: (id) => bool } for the favorites filter, and
 *   `collectionTotals` (default true): rank a container by what it holds, its
 *   nested systems' books included. Off when the grid lists those systems
 *   beside it, where its card stands for its own shelf alone.
 */
export function applySystemSortFilter<S extends SortableSystem>(
  systems: S[],
  state: Partial<SortFilterState> | null | undefined,
  opts: { isFavorite?: (id: string) => boolean; collectionTotals?: boolean } = {}
): S[] {
  const { sort = 'name', order = 'asc', filters = {} } = state || {}
  const { isFavorite, collectionTotals = true } = opts
  const search = (filters.search || '').trim().toLowerCase()
  let out = systems.filter((s) => {
    if (search && !(s.name || '').toLowerCase().includes(search)) return false
    if (filters.explicit !== undefined && Boolean(s.is_explicit) !== filters.explicit) return false
    if (filters.genre && !has(s.genres, filters.genre)) return false
    if (filters.family && !has(s.system_family, filters.family)) return false
    if (filters.parent_system && !has(s.parent_system, filters.parent_system)) return false
    if (filters.edition && !has(s.edition, filters.edition)) return false
    const dice = firstValue(filters.dice)
    if (dice && !has(s.dice_materials, dice)) return false
    if (filters.favorites === true && isFavorite && !isFavorite(s.id)) return false
    if (!matchesTagQuery(filters.tags, s.tags)) return false
    return true
  })
  const dir = order === 'desc' ? -1 : 1
  // A collection's own shelf is often empty, so it ranks by what it holds.
  const books = (s: SortableSystem) =>
    (collectionTotals ? s.collection_book_count : null) ?? s.book_count ?? 0
  const pages = (s: SortableSystem) =>
    (collectionTotals ? s.collection_page_count : null) ?? s.total_page_count ?? 0
  const cmp: Record<string, SystemCompare> = {
    name: (a, b) => a.name.localeCompare(b.name),
    book_count: (a, b) => books(a) - books(b),
    page_count: (a, b) => pages(a) - pages(b),
    year: (a, b) => {
      const ay = a.year == null ? Infinity : a.year
      const by = b.year == null ? Infinity : b.year
      return ay - by
    },
  }
  const fn = cmp[sort] || cmp.name
  out = [...out].sort((a, b) => dir * fn(a, b))
  return out
}
