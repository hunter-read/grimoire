import type { Dispatch, SetStateAction } from 'react'
import { campaigns, type Schema } from '../../../api'
import type { Translate } from '../../../i18n'
import { reportError } from './wikiViewHelpers'
import type { SetSelectedId } from './useWikiNoteParam'
import type { LoadList } from './useWikiPageList'

type WikiPage = Schema<'WikiPageListItem'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>

interface Options {
  campaignId: string
  page: WikiPageDetail | null
  setPage: Dispatch<SetStateAction<WikiPageDetail | null>>
  selectedId: string | null
  setSelectedId: SetSelectedId
  showHidden: boolean
  loadList: LoadList
  t: Translate
}

/**
 * Writes to a single page that don't go through the editor: deleting the open
 * note, hiding or unhiding a note for yourself, and the quick icon, tint,
 * visibility and sharing changes made from a tree row or the note's header.
 */
export default function useWikiPageActions({
  campaignId,
  page,
  setPage,
  selectedId,
  setSelectedId,
  showHidden,
  loadList,
  t,
}: Options) {
  const handleDelete = async () => {
    if (!page || !confirm(t('wiki.deleteConfirm', { title: page.title }))) return
    try {
      await campaigns.deleteWikiPage(campaignId, page.id)
    } catch (e) {
      // Nothing was deleted, so the note stays open as it was.
      reportError(e)
      return
    }
    setSelectedId(null)
    setPage(null)
    loadList()
  }

  // --- Per-user hiding ---
  // Hiding is available on any note the user can see, including ones they can
  // neither edit nor delete — it only affects their own view.
  const toggleHidden = async (p: Pick<WikiPage, 'id' | 'is_hidden'>) => {
    try {
      if (p.is_hidden) await campaigns.unhideWikiPage(campaignId, p.id)
      else await campaigns.hideWikiPage(campaignId, p.id)
    } catch (e) {
      reportError(e)
      return
    }
    // A note that has just been hidden leaves the list unless hidden notes are
    // being shown, so don't try to keep it selected.
    const keep = p.is_hidden || showHidden ? selectedId : null
    if (!keep && page?.id === p.id) {
      setSelectedId(null)
      setPage(null)
    }
    loadList(keep || undefined)
  }

  // Quick icon/tint change without entering the full editor. Updates the list
  // (and the open page, if it's the one changed) so the change shows immediately.
  const patchPage = async (
    pageId: string,
    patch: Pick<Schema<'WikiPageUpdate'>, 'icon' | 'icon_color'>
  ) => {
    try {
      await campaigns.updateWikiPage(campaignId, pageId, patch)
    } catch (e) {
      reportError(e)
      return
    }
    loadList(selectedId)
    if (page?.id === pageId) setPage((p) => (p ? { ...p, ...patch } : p))
  }
  const changeIcon = (pageId: string, icon: string | null) =>
    void patchPage(pageId, { icon: icon || '' })
  const changeIconColor = (pageId: string, iconColor: string | null) =>
    void patchPage(pageId, { icon_color: iconColor || '' })

  // Change a page's visibility from its row glyph or the header badge. Switching
  // away from "members" clears the share list to mirror PageEditor's save
  // behaviour.
  const changePageVisibility = async (pageId: string, visibility: string) => {
    const payload: Schema<'WikiPageUpdate'> = { visibility }
    if (visibility !== 'members') {
      payload.shared_user_ids = []
      payload.shared_write_user_ids = []
    }
    try {
      await campaigns.updateWikiPage(campaignId, pageId, payload)
    } catch (e) {
      reportError(e)
      return
    }
    if (page?.id === pageId) {
      setPage((p) =>
        p
          ? {
              ...p,
              visibility,
              shared_user_ids: visibility === 'members' ? p.shared_user_ids : [],
              shared_write_user_ids: visibility === 'members' ? p.shared_write_user_ids : [],
            }
          : p
      )
    }
    loadList(selectedId)
  }
  const changeVisibility = (visibility: string) => {
    if (page) void changePageVisibility(page.id, visibility)
  }

  // Set who can read and who can edit the open Private page. Write implies
  // read, which the server also enforces.
  const changeShares = async (sharedIds: string[], writeIds: string[]) => {
    if (!page) return
    try {
      await campaigns.updateWikiPage(campaignId, page.id, {
        shared_user_ids: sharedIds,
        shared_write_user_ids: writeIds,
      })
    } catch (e) {
      reportError(e)
      return
    }
    setPage((p) => (p ? { ...p, shared_user_ids: sharedIds, shared_write_user_ids: writeIds } : p))
  }

  return {
    handleDelete,
    toggleHidden,
    changeIcon,
    changeIconColor,
    changePageVisibility,
    changeVisibility,
    changeShares,
  }
}
