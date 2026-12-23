import { useState, useEffect, useRef, useCallback } from 'react'
import { campaigns, type Schema } from '../../../api'
import type { SetSelectedId } from './useWikiNoteParam'

type WikiPage = Schema<'WikiPageListItem'>

/** Reloads the page list, optionally selecting a page once it has arrived. */
export type LoadList = (selectId?: string | null) => void

/**
 * The campaign's page list, as the sidebar tree shows it, and the filters that
 * shape the request for it. Loaded on mount, again when the campaign changes,
 * and again when a filter is toggled.
 */
export default function useWikiPageList(
  campaignId: string,
  isMobile: boolean,
  setSelectedId: SetSelectedId
) {
  const [pages, setPages] = useState<WikiPage[] | null>(null)
  // The list could not be fetched; shown in place of the tree until it can.
  const [listFailed, setListFailed] = useState(false)
  // Sidebar filters. Deliberately plain state rather than saved filters: these
  // are a "what am I looking at right now" toggle, not a stored view.
  const [onlyMine, setOnlyMine] = useState(false)
  const [showHidden, setShowHidden] = useState(false)

  // Kept identity-stable (the current selection is read through the state
  // updater rather than closed over) because it feeds `openPage`, which reaches
  // the memoized ReactMarkdown component map in WikiMarkdown — see the note
  // there. `isMobile` is read via a ref for the same reason.
  const isMobileRef = useRef(isMobile)
  isMobileRef.current = isMobile
  // The filters feed the request rather than being applied client-side, so the
  // list the server sends is exactly what the tree shows. Read through refs for
  // the same identity-stability reason as `isMobile` above.
  const filtersRef = useRef({ mine: onlyMine, includeHidden: showHidden })
  filtersRef.current = { mine: onlyMine, includeHidden: showHidden }
  // Counts requests for the list: an answer overtaken by another is dropped.
  const ticket = useRef(0)
  const loadList: LoadList = useCallback(
    (selectId?: string | null) => {
      const mine = ++ticket.current
      campaigns
        .listWikiPages(campaignId, filtersRef.current)
        .then((list) => {
          setListFailed(false)
          setPages((shown) => (shown === null || mine === ticket.current ? list : shown))
          setSelectedId((current) => {
            if (selectId) return selectId
            // Desktop auto-opens the first page so the pane isn't empty. On mobile the
            // tree and note swap full-screen, so auto-opening would drop the user into
            // a note instead of the page list — land them on the list instead.
            if (list.length && !current && !isMobileRef.current) return list[0].id
            return current
          })
        })
        // A list already on screen stays; only a first load that fails has
        // nothing to show, and says so instead of spinning.
        .catch(() => setListFailed(true))
    },
    // setSelectedId is itself memoized on the (stable) setSearchParams, so
    // listing it here doesn't cost this callback its identity stability.
    [campaignId, setSelectedId]
  )

  // The same list again after a change made elsewhere. Never moves the
  // selection, and one that says nothing new is dropped: a new array redraws
  // the open note, whose links are resolved against it.
  const refreshList = useCallback(async () => {
    const mine = ++ticket.current
    const list = await campaigns.listWikiPages(campaignId, filtersRef.current)
    if (mine !== ticket.current) return
    setPages((shown) => (JSON.stringify(shown) === JSON.stringify(list) ? shown : list))
  }, [campaignId])

  useEffect(() => {
    loadList()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [campaignId])

  // Re-fetch when a filter changes. Separate from the mount effect so switching
  // campaigns and toggling a filter don't have to share one dependency list.
  const firstFilterRun = useRef(true)
  useEffect(() => {
    if (firstFilterRun.current) {
      firstFilterRun.current = false
      return
    }
    loadList()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onlyMine, showHidden])

  return {
    pages,
    setPages,
    listFailed,
    onlyMine,
    setOnlyMine,
    showHidden,
    setShowHidden,
    filtersRef,
    loadList,
    refreshList,
  }
}
