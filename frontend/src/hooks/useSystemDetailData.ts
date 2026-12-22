import { useState, useEffect } from 'react'
import api, { compendium as compendiumApi, type Schema } from '../api'
import type { SavedPreset } from '../components/library/SortFilterBar'
import useSavedFilters from './useSavedFilters'
import { savedFilterScope, type GameType } from '../utils/armory'
import type { SystemSearchResults } from './useSystemSearch'
import { bookFilterParams, withQuery } from '../utils/browseParams'
import {
  foldersToTags,
  type BookFilter,
  type SetState,
} from '../components/system/systemDetailHelpers'

type Book = Schema<'BookOut'>

export interface SystemDetailDataOptions {
  systemId: string | undefined
  /**
   * Which section the shelf is in, from the route: the system itself is not
   * loaded yet when its default preset is picked, and the Armory's presets are
   * its own.
   */
  gameType: GameType
  searchResults: SystemSearchResults | null
  bookFilter: BookFilter
  setBookFilter: SetState<BookFilter>
  defaultApplied: boolean
  setDefaultApplied: SetState<boolean>
}

/**
 * What SystemDetailView loads beside the shelf itself: the system's compendium
 * links, its book folder tags, the books matching the in-system search, and the
 * saved books filter presets (applying the user's default once).
 */
export default function useSystemDetailData({
  systemId,
  gameType,
  searchResults,
  bookFilter,
  setBookFilter,
  defaultApplied,
  setDefaultApplied,
}: SystemDetailDataOptions) {
  // Undefined while loading, null if it could not be read.
  const [compendium, setCompendium] = useState<Schema<'CompendiumSummary'> | null | undefined>(
    undefined
  )
  // Book subcategory folder tags, keyed by BookFolder path
  // ("{systemId}/{category}/{subfolder…}"). Loaded once per system; edited
  // inline on each folder group header (issue #235 follow-up).
  const [bookFolderTags, setBookFolderTags] = useState<Record<string, string[]>>({})
  const [editingFolderKey, setEditingFolderKey] = useState<string | null>(null)
  // Books whose title or metadata match the in-system search, shown above the
  // page hits. Asked of the server with the shelf's filters, so they honour the
  // same tag/favourite filters as the grid.
  const [matchedBooks, setMatchedBooks] = useState<Book[]>([])

  // What is linked to the system's compendium decides whether it has the tab.
  useEffect(() => {
    let cancelled = false
    setCompendium(undefined)
    if (!systemId) return undefined
    compendiumApi
      .get(systemId)
      .then((summary) => !cancelled && setCompendium(summary))
      .catch(() => !cancelled && setCompendium(null))
    return () => {
      cancelled = true
    }
  }, [systemId])

  // Load book subcategory folder tags for this system.
  useEffect(() => {
    api
      .get(`/systems/${systemId}/book-folders`)
      .then((r) => setBookFolderTags(foldersToTags(r)))
      .catch(() => setBookFolderTags({}))
  }, [systemId])

  useEffect(() => {
    if (!searchResults?.query) {
      setMatchedBooks([])
      return undefined
    }
    let cancelled = false
    const params = {
      ...bookFilterParams(bookFilter.filters || {}),
      q: searchResults.query,
      limit: 50,
    }
    api
      .get(withQuery(`/systems/${systemId}/books`, params))
      .then((r) => !cancelled && setMatchedBooks((r as { books?: Book[] })?.books || []))
      .catch(() => !cancelled && setMatchedBooks([]))
    return () => {
      cancelled = true
    }
  }, [searchResults, systemId, bookFilter.filters])

  const {
    saved: savedBookFilters,
    loaded: bookFiltersLoaded,
    defaultFilter: defaultBookFilter,
    save: saveBookPreset,
    setDefault: setBookPresetDefault,
    remove: removeBookPreset,
  } = useSavedFilters(savedFilterScope('books', gameType)) as {
    saved: SavedPreset[]
    loaded: boolean
    defaultFilter: { state?: BookFilter } | null
    save: (name: string, state: BookFilter, opts?: unknown) => void
    setDefault: (...args: unknown[]) => void
    remove: (...args: unknown[]) => void
  }

  // Apply the user's default books preset once on load.
  useEffect(() => {
    if (bookFiltersLoaded && !defaultApplied) {
      if (defaultBookFilter?.state) setBookFilter(defaultBookFilter.state)
      setDefaultApplied(true)
    }
    // `setBookFilter` is a useSessionState setter, rebuilt every render; the
    // defaultApplied guard already makes this run exactly once.
  }, [bookFiltersLoaded, defaultApplied, defaultBookFilter]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleSaveBookPreset = (name: string, opts?: unknown) =>
    saveBookPreset(name, bookFilter, opts)

  // Persist a book folder's tags and reflect them locally. ``path`` is the full
  // BookFolder path ("{systemId}/{category}/{subfolder…}").
  const saveBookFolderTags = (path: string, tags: string[]) => {
    setBookFolderTags((prev) => ({ ...prev, [path]: tags }))
    setEditingFolderKey(null)
    api
      .patch(`/systems/${systemId}/book-folders`, { path, tags })
      .catch(() =>
        api
          .get(`/systems/${systemId}/book-folders`)
          .then((r) => setBookFolderTags(foldersToTags(r)))
      )
  }

  return {
    compendium,
    setCompendium,
    bookFolderTags,
    editingFolderKey,
    setEditingFolderKey,
    saveBookFolderTags,
    matchedBooks,
    savedBookFilters,
    handleSaveBookPreset,
    setBookPresetDefault,
    removeBookPreset,
  }
}
