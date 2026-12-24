import { useEffect, useRef, type Dispatch, type SetStateAction } from 'react'
import useSessionState from './useSessionState'
import useRestoredView from './useRestoredView'
import { getUserPrefs } from './useUserPrefs'
import type { SavedFiltersResult } from './useSavedFilters'
import type { SortFilterState } from '../components/library/FilterModal'

/** A gallery's sort + filter state, as stored and as saved in a preset. */
export type SortFilter = SortFilterState

export const DEFAULT_SORT_FILTER: SortFilter = { sort: 'name', order: 'asc', filters: {} }

/** Where the library starts: by name, in the order chosen in Preferences. */
export function librarySortFilter(): SortFilter {
  return { ...DEFAULT_SORT_FILTER, order: getUserPrefs().librarySort === 'za' ? 'desc' : 'asc' }
}

/**
 * The sort/filter state for a gallery, plus the "apply the saved default" rule.
 *
 * Split out of the views because the two halves have to agree, and getting that
 * wrong is what caused the back-button bug: the state lived in plain `useState`,
 * so leaving the page and returning remounted the view with the built-in
 * default, and the "apply the user's default preset" effect then fired again and
 * overwrote whatever the user had actually been looking at.
 *
 * The rule has two halves, and both matter:
 *
 *  * **Arriving fresh** — from anywhere else in the app, or a reload — applies
 *    the user's default preset. That is the whole point of setting a default,
 *    and it has to keep working every time, not just the first time in a
 *    session.
 *  * **Coming back** — the in-app back button from an item opened out of this
 *    view — restores exactly what the user was looking at, filters included.
 *
 * Which one applies is decided by `useRestoredView`: the back button navigates
 * with an explicit `restoreView` flag, and nothing else does. An earlier version
 * inferred it from "is anything in sessionStorage", which conflated the two —
 * once the user had touched the filters even once, *every* later visit counted
 * as a return and the default never came back for the rest of the session.
 *
 * `restore: false` makes a fresh visit ignore what is already in storage and
 * replace it with this visit's state, which is then waiting to be read back if
 * the user drills in and returns.
 *
 * `seeded` says `initial` is not a built-in default but state the visit arrived
 * with - a shared or bookmarked address (see useUrlSortFilterState). It is used
 * as given: neither the stored state nor the default preset replaces it.
 *
 * @param {string} key    sessionStorage key, unique per scope
 * @param {object} saved  the useSavedFilters() result for this scope
 * @param {object} [initial]  the built-in state before any default preset
 * @param {object} [opts]
 * @param {boolean} [opts.seeded=false]  `initial` came with the visit; keep it
 * @returns [sortFilter, setSortFilter]
 */
export default function useSortFilterState<S extends object = SortFilterState>(
  key: string,
  saved: Pick<SavedFiltersResult, 'loaded' | 'defaultFilter'>,
  initial: S = DEFAULT_SORT_FILTER as unknown as S,
  { seeded = false }: { seeded?: boolean } = {}
): [S, Dispatch<SetStateAction<S>>] {
  const restoreView = useRestoredView()
  const [sortFilter, setSortFilter] = useSessionState<S>(key, initial, {
    restore: restoreView && !seeded,
  })

  const applied = useRef(false)

  useEffect(() => {
    if (applied.current || !saved.loaded) return
    applied.current = true
    // A return trip already shows the user's own filtering — including the case
    // where they deliberately cleared the default away before drilling in. An
    // address that names its own filtering is followed as written.
    if (restoreView || seeded) return
    if (saved.defaultFilter?.state) setSortFilter(saved.defaultFilter.state as unknown as S)
    // setSortFilter is stable enough for this one-shot effect; re-running on its
    // identity would re-apply the default after the user changes something.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saved.loaded, saved.defaultFilter, restoreView, seeded])

  return [sortFilter, setSortFilter]
}
