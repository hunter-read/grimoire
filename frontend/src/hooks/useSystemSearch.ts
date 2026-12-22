import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react'
import api, { type Schema } from '../api'

export type SystemSearchResults = Schema<'SearchResponse'>

export interface SystemSearch {
  searchQuery: string
  /** The last response; null when the box holds fewer than two characters. */
  searchResults: SystemSearchResults | null
  searching: boolean
  handleSearchInput: (e: ChangeEvent<HTMLInputElement>) => void
  clearSearch: () => void
}
import useSessionState from './useSessionState'

/**
 * The in-system search box on SystemDetailView.
 *
 * Extracted from that view so its ~900 lines are not also carrying the debounce
 * and the restore-on-back rule. Queries shorter than two characters clear the
 * results rather than search, so a single stray keystroke does not fire a
 * request per character.
 *
 * `restoreView` re-runs the query on mount, which is what makes a search
 * survive a trip into the reader and back; arriving at the system fresh starts
 * with an empty box.
 */
export default function useSystemSearch(
  systemId: string | number | undefined,
  restoreView: boolean
): SystemSearch {
  const [searchQuery, setSearchQuery] = useSessionState(
    `grimoire:system:${systemId}:search-query`,
    '',
    { restore: restoreView }
  )
  // Kept with the system they came from, so a hook given a new `systemId`
  // never shows - or has searched for - the last system's results under it,
  // not even for the render before the reset below. SystemDetailRoute remounts
  // the view for each system, so in the app a new system is a new hook; this
  // and the reset keep the hook right for a caller that does not.
  const [answer, setAnswer] = useState<{
    systemId: typeof systemId
    results: SystemSearchResults
  } | null>(null)
  const searchResults = answer && answer.systemId === systemId ? answer.results : null
  const setSearchResults = useCallback(
    (results: SystemSearchResults | null) => setAnswer(results ? { systemId, results } : null),
    [systemId]
  )
  const [searching, setSearching] = useState(false)
  const searchTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  // Each search is numbered, and only the newest one's answer is kept: a query
  // on a common word can answer after a quicker one typed later, and would
  // otherwise replace its results. Clearing the box or leaving the system
  // retires whatever is still running the same way.
  const searchId = useRef(0)

  const doSearch = useCallback(
    (q: string) => {
      const current = ++searchId.current
      const latest = () => current === searchId.current
      if (q.length < 2) {
        setSearchResults(null)
        setSearching(false)
        return
      }
      setSearching(true)
      api
        .get(`/search?q=${encodeURIComponent(q)}&system_id=${systemId}`)
        .then((r) => {
          if (!latest()) return
          setSearchResults(r as SystemSearchResults)
          setSearching(false)
        })
        .catch(() => {
          if (latest()) setSearching(false)
        })
    },
    [systemId, setSearchResults]
  )

  // Another system's answer must not land in this one's results, and a new
  // `systemId` starts with an empty box. `restoreView` says how this mount
  // began, not how the reader reached the new system, so it cannot be trusted
  // to restore that system's query; a return to a system remounts the view
  // (SystemDetailRoute), which is where its query is restored.
  const previousSystem = useRef(systemId)
  useEffect(() => {
    if (previousSystem.current === systemId) return
    previousSystem.current = systemId
    clearTimeout(searchTimer.current)
    setSearchQuery('')
    // Numbered, so whatever the last system had running is retired.
    doSearch('')
  }, [systemId, doSearch, setSearchQuery])

  // Re-run the search on mount only when returning to the view (e.g. back from
  // the reader); a fresh navigation starts with an empty box.
  useEffect(() => {
    if (restoreView && searchQuery && searchQuery.length >= 2) doSearch(searchQuery)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // A debounced query still pending when the view unmounts must not fire.
  useEffect(() => () => clearTimeout(searchTimer.current), [])

  const handleSearchInput = (e: ChangeEvent<HTMLInputElement>) => {
    const v = e.target.value
    setSearchQuery(v)
    clearTimeout(searchTimer.current)
    // Too short to search: clear now rather than after the debounce, so a
    // search still running cannot land its results under the emptied box.
    if (v.length < 2) doSearch(v)
    else searchTimer.current = setTimeout(() => doSearch(v), 350)
  }

  const clearSearch = () => {
    clearTimeout(searchTimer.current)
    searchId.current += 1
    setSearchQuery('')
    setSearchResults(null)
    setSearching(false)
  }

  return {
    searchQuery,
    searchResults,
    searching,
    handleSearchInput,
    clearSearch,
  }
}
