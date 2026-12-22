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
  const [searchResults, setSearchResults] = useState<SystemSearchResults | null>(null)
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
    [systemId]
  )

  // Another system's answer must not land in this one's results.
  const previousSystem = useRef(systemId)
  useEffect(() => {
    if (previousSystem.current === systemId) return
    previousSystem.current = systemId
    searchId.current += 1
    clearTimeout(searchTimer.current)
    setSearchResults(null)
    setSearching(false)
  }, [systemId])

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
    searchTimer.current = setTimeout(() => doSearch(v), 350)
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
