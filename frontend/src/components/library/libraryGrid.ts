// What the Library and the Armory show, worked out from the systems list once
// per change rather than on every render: with a few thousand systems the sort
// alone is felt, and a render happens for every card selected.

import type { Schema } from '../../api'
import type { SortFilterState } from './FilterModal'
import { applySystemSortFilter } from './applySystemSortFilter'

type SystemSummary = Schema<'SystemSummary'>

/** The library's systems, split into what each part of the page draws. */
export interface LibraryGrid {
  /** Every regular system this user can see, before the bar narrows it. */
  gridSystems: SystemSummary[]
  /** The grid itself: `gridSystems` filtered and sorted by the bar. */
  normalSystems: SystemSummary[]
  /** The ids a selection range runs over, in display order (no containers). */
  selectableIds: string[]
  /** Whether a container exists to flatten, so the group toggle means something. */
  hasContainers: boolean
  /** The special collections strip (system-agnostic and one-page), A-Z. */
  specialSystems: SystemSummary[]
  /** Whether the library holds any browsable regular system at all. */
  hasNormalSystems: boolean
  /** Whether the library has no browsable systems of any kind. */
  isEmptyLibrary: boolean
}

export interface LibraryGridOptions {
  sortFilter: SortFilterState
  /** Containers show as one card (true) or are flattened into their children. */
  grouped: boolean
  isFavorite: (id: string) => boolean
}

// A container folder holds systems rather than books of its own, so it stays
// visible on the strength of its children (issues #261, #262).
const visible = (s: SystemSummary) =>
  s.book_count > 0 || Boolean(s.container_kind && s.child_count > 0)

// "Special" collections (system-agnostic + one-page/small RPGs) are grouped
// together above the regular game systems and shown as compact chips.
// Container folders ("Dungeons & Dragons" holding its editions, "d20 System"
// holding its family members) are ordinary library entries in the main grid.
const isSpecial = (s: SystemSummary) => Boolean(s.is_system_agnostic || s.is_one_page)

// One-page collections are the exception to flattening. Their whole purpose
// is to keep a pile of tiny one-book games out of the main grid, so spilling
// dozens of them into it is exactly what the collection exists to prevent -
// the container keeps its chip in the Special Collections strip and its
// children stay reachable by drilling in, grouped or not.
const isOnePageChild = (s: SystemSummary) => Boolean(s.parent_id && s.parent_is_one_page)

/** Split `systems` into the page's sections, filtered and sorted. */
export function buildLibraryGrid(
  systems: SystemSummary[],
  { sortFilter, grouped, isFavorite }: LibraryGridOptions
): LibraryGrid {
  // Grouped (default): containers show as one card and their children are
  // reached by drilling in, so the children stay out of the grid. Flattened:
  // the containers themselves drop out and their children take their place, so
  // the grid is a plain list of real systems (never both, which would show the
  // same games twice). A container holding books of its own - its shared shelf
  // (issue #446) - keeps a card even then, since those books are on no child's.
  // Special collections keep their own chip strip either way.
  const inGrid = (s: SystemSummary) =>
    visible(s) &&
    !isSpecial(s) &&
    !isOnePageChild(s) &&
    (grouped ? !s.parent_id : !s.container_kind || s.book_count > 0)

  // The subtitle's denominator, so it only ever counts systems already scoped
  // to the user by /systems.
  const gridSystems = systems.filter(inGrid)

  // The bar filters (genre/family/explicit/favorites/tags), then sorts. A
  // grouped container's card stands for everything in it, so it ranks by that;
  // flattened, its children sit beside it and its card is its own shelf only.
  const normalSystems = applySystemSortFilter(gridSystems, sortFilter, {
    isFavorite,
    collectionTotals: grouped,
  })

  // Bulk tagging and bulk edit are undefined for a container (it holds systems,
  // not books of its own), so it never takes part in a selection - including as
  // a member of a shift-click range. One-page containers live in the special
  // strip, so in practice this covers parent/family/publisher shelves.
  const selectableIds = normalSystems.filter((s) => !s.container_kind).map((s) => s.id)

  return {
    gridSystems,
    normalSystems,
    selectableIds,
    hasContainers: systems.some((s) => s.container_kind && !isSpecial(s) && s.child_count > 0),
    specialSystems: systems
      .filter((s) => visible(s) && isSpecial(s))
      .sort((a, b) => a.name.localeCompare(b.name)),
    // Special-only libraries skip the "Game Systems" section and rely on the
    // special-collection chips above.
    hasNormalSystems: gridSystems.length > 0,
    // Container children count here even while grouped: a library holding only
    // a container is not empty, it just needs drilling into.
    isEmptyLibrary: !systems.some(visible),
  }
}
