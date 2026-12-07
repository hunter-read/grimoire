import { useState, useEffect, useCallback } from 'react'
import { campaigns, type Schema } from '../../../api'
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
  // Heading a [[Page:#Heading]] link asked for, pending the target page loading.
  const [pendingHeading, setPendingHeading] = useState<string | null>(null)

  useEffect(() => {
    if (!selectedId) {
      setPage(null)
      return
    }
    setEditing(false)
    // Switching notes (or campaigns) before the last request answers would let
    // a slow response for the old note land after the new one, showing it under
    // the new selection - and saving to it (issue #705). Drop any response the
    // selection has since moved past.
    let ignore = false
    campaigns
      .getWikiPage(campaignId, selectedId)
      .then((loaded) => {
        if (!ignore) setPage(loaded)
      })
      .catch(() => {
        if (!ignore) setPage(null)
      })
    return () => {
      ignore = true
    }
  }, [campaignId, selectedId])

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

  return { page, setPage, editing, setEditing, openPage }
}
