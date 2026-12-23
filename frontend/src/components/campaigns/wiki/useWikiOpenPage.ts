import { useState, useEffect, useCallback, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { campaigns, type ApiError, type Schema } from '../../../api'
import { headingDomId } from '../wikiHeadings'
import type { SetSelectedId } from './useWikiNoteParam'
import type { LoadList } from './useWikiPageList'

type WikiPageDetail = Schema<'WikiPageDetailOut'>

/**
 * The note the URL has open, fetched in full, plus whether it is being edited
 * and the [[link]] follower that navigates to (and scrolls within) another one.
 */
export default function useWikiOpenPage(
  campaignId: string,
  selectedId: string | null,
  setSelectedId: SetSelectedId,
  loadList: LoadList
) {
  const [page, setPage] = useState<WikiPageDetail | null>(null)
  const [editing, setEditing] = useState(false)
  // A page just made elsewhere to be written in - a session report - opens in
  // the editor, the once.
  const location = useLocation()
  const navigate = useNavigate()
  const state = location.state as { editNote?: string } | null
  const editOnOpen = useRef(state?.editNote)
  // Used up at once, or going back to this entry would open the editor again.
  useEffect(() => {
    if (state?.editNote) void navigate(location, { replace: true, state: null })
  }, [state, location, navigate])
  // The page as somebody else has since saved it, while an editor is open here.
  const [newer, setNewer] = useState<WikiPageDetail | null>(null)
  // Heading a [[Page:#Heading]] link asked for, pending the target page loading.
  const [pendingHeading, setPendingHeading] = useState<string | null>(null)

  useEffect(() => {
    if (!selectedId) {
      setPage(null)
      return
    }
    setEditing(false)
    setNewer(null)
    // Switching notes (or campaigns) before the last request answers would let
    // a slow response for the old note land after the new one, showing it under
    // the new selection - and saving to it (issue #705). Drop any response the
    // selection has since moved past.
    let ignore = false
    campaigns
      .getWikiPage(campaignId, selectedId)
      .then((loaded) => {
        if (ignore) return
        setPage(loaded)
        if (editOnOpen.current === loaded.id && loaded.can_edit) setEditing(true)
        editOnOpen.current = undefined
      })
      .catch(() => {
        if (!ignore) setPage(null)
      })
    return () => {
      ignore = true
    }
  }, [campaignId, selectedId])

  // Read again after a change made elsewhere. Reading, the new text shows; with
  // an editor open it is only kept to be told about, and the draft stays.
  const selectedRef = useRef(selectedId)
  selectedRef.current = selectedId
  const refreshPage = useCallback(
    async (inEditor: boolean) => {
      if (!selectedId) return
      let loaded: WikiPageDetail
      try {
        loaded = await campaigns.getWikiPage(campaignId, selectedId)
      } catch (e) {
        // Deleted (404), or no longer shared (403). What is being written is
        // still theirs.
        const gone = [403, 404].includes((e as ApiError).status ?? 0)
        if (!gone || inEditor || selectedRef.current !== selectedId) return
        setPage(null)
        setSelectedId(null)
        return
      }
      if (selectedRef.current !== selectedId) return
      if (inEditor) setNewer(loaded)
      else setPage((shown) => (shown?.id === loaded.id ? keepUnchanged(shown, loaded) : loaded))
    },
    [campaignId, selectedId, setSelectedId]
  )

  // The editor closed: show what the page says now, whichever version stood.
  useEffect(() => {
    if (editing || !newer) return
    setNewer(null)
    void refreshPage(false)
  }, [editing, newer, refreshPage])

  // Follow a [[link]]. WikiMarkdown has already resolved the target page (by id
  // when the link is pinned, else by title); a null target means it isn't visible
  // to this user or doesn't exist yet, so we refresh in case the list is stale.
  // `heading` is the link's :#Heading suffix — held until the target page's body
  // has rendered, then scrolled to by the effect below.
  //
  // Memoized because it reaches WikiMarkdown, where it feeds the memoized
  // ReactMarkdown component map. A new identity here rebuilds that map, which
  // remounts every embed in the note — resetting the book title an EmbedCard
  // has fetched back to the generic label. Any parent re-render (hovering a
  // sidebar row) would otherwise make the titles flicker.
  const openPage = useCallback(
    (target: { id: string } | null, heading?: string | null) => {
      if (!target) {
        loadList()
        return
      }
      setPendingHeading(heading || null)
      setSelectedId(target.id)
    },
    [loadList, setSelectedId]
  )

  // Scroll to the heading a cross-page [[Page:#Heading]] link asked for, once the
  // destination body is on screen. Cleared after one attempt so it doesn't fire
  // again on an unrelated re-render.
  useEffect(() => {
    if (!pendingHeading || !page) return
    const id = headingDomId(pendingHeading)
    // Wait a frame so ReactMarkdown has committed the heading elements.
    const raf = requestAnimationFrame(() => {
      document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
      setPendingHeading(null)
    })
    return () => cancelAnimationFrame(raf)
  }, [pendingHeading, page])

  return { page, setPage, editing, setEditing, openPage, newer, refreshPage }
}

// The same object when nothing differs, and the same pins when those don't, so
// a change to one part of the page leaves the rest of it undisturbed.
function keepUnchanged(shown: WikiPageDetail, loaded: WikiPageDetail): WikiPageDetail {
  const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)
  if (same(shown, loaded)) return shown
  return same(shown.pins, loaded.pins) ? { ...loaded, pins: shown.pins } : loaded
}
