import { useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'

/** Same contract as a useState setter, including the functional-updater form. */
export type SetSelectedId = (
  next: string | null | ((current: string | null) => string | null)
) => void

/**
 * The open note, which lives in the URL (`?note=<id>`) so a note is linkable:
 * it can be opened in a new tab, bookmarked, and shared (issue #313). The param
 * is the single source of truth — there is no mirrored state to drift from it.
 */
export default function useWikiNoteParam(campaignId: string) {
  const [searchParams, setSearchParams] = useSearchParams()
  const selectedId = searchParams.get('note')
  // Same contract as a useState setter, including the functional-updater form,
  // so every existing call site is unchanged. Replaces history entries rather
  // than pushing: clicking through the sidebar shouldn't bury the page the user
  // arrived from under one back-step per note.
  const setSelectedId: SetSelectedId = useCallback(
    (next: string | null | ((current: string | null) => string | null)) => {
      setSearchParams(
        (prev) => {
          const current = prev.get('note')
          const value = typeof next === 'function' ? next(current) : next
          if (value === current) return prev
          const params = new URLSearchParams(prev)
          if (value) params.set('note', value)
          else params.delete('note')
          return params
        },
        { replace: true }
      )
    },
    [setSearchParams]
  )
  // URL for a note, used by the note-linking controls (sidebar rows, backlink
  // chips), which are real links so middle click / ctrl-click opens a note in
  // its own tab (issue #313). Built from the notes route rather than the live
  // location so it is correct no matter which note is currently open.
  const noteHref = useCallback(
    (id: string) => `/campaigns/${campaignId}/notes?note=${encodeURIComponent(id)}`,
    [campaignId]
  )
  return { selectedId, setSelectedId, noteHref }
}
