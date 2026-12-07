import { useState, useEffect, useRef, type DragEvent } from 'react'
import { campaigns, type Schema } from '../../../api'
import type { Translate } from '../../../i18n'
import { descendantIds } from '../wikiShared'
import {
  dropZone,
  flattenOrder,
  orderedSiblings,
  reportError,
  type DropWhere,
} from './wikiViewHelpers'
import type { LoadList } from './useWikiPageList'

type WikiPage = Schema<'WikiPageListItem'>

/**
 * Rearranging the page tree: drag a row to reorder or reparent it (onto
 * another row, or onto the empty space below the tree to move it to the root),
 * or Alt+Up / Alt+Down on a focused row to swap it with a sibling.
 */
export default function useWikiTreeReorder(
  campaignId: string,
  pages: WikiPage[] | null,
  loadList: LoadList,
  t: Translate
) {
  const dragId = useRef<string | null>(null)
  // Live drop indicator: { id, where: 'before' | 'after' | 'inside' }.
  const [dropTarget, setDropTarget] = useState<{ id: string; where: DropWhere } | null>(null)
  // Spoken outcome of a keyboard reorder ("Moved Lore to position 2 of 5").
  const [treeStatus, setTreeStatus] = useState('')
  // The page a keyboard reorder just moved. Its row re-renders in a new place
  // once the list reloads, so focus is put back on it then.
  const refocusAfterMove = useRef<string | null>(null)
  useEffect(() => {
    const id = refocusAfterMove.current
    if (!id || !pages) return
    refocusAfterMove.current = null
    document.querySelector<HTMLElement>(`[data-wiki-page-link="${CSS.escape(id)}"]`)?.focus()
  }, [pages])

  // --- Drag to reorder / reparent pages (owner only) ---
  const onPageDragStart = (e: DragEvent<HTMLDivElement>, id: string) => {
    dragId.current = id
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
  }

  const onPageDragOver = (e: DragEvent<HTMLDivElement>, target: WikiPage) => {
    e.preventDefault()
    const id = dragId.current
    if (!id || id === target.id) return
    setDropTarget({ id: target.id, where: dropZone(e) })
  }

  // Drop onto the top-level zone: move the dragged page to the root (end of list).
  const onDropOnRoot = async () => {
    const id = dragId.current
    dragId.current = null
    setDropTarget(null)
    if (!id) return
    const dragged = pages?.find((p) => p.id === id)
    if (!dragged) return
    try {
      if (dragged.parent_id) {
        await campaigns.updateWikiPage(campaignId, id, { parent_id: '' })
      }
      // Reorder to the end of the root list.
      const order = flattenOrder((pid) =>
        orderedSiblings(pages, pid)
          .filter((p) => p.id !== id)
          .concat(pid === null ? [dragged] : [])
      )
      await campaigns.reorderWikiPages(campaignId, order)
    } catch (e) {
      reportError(e)
    }
    // Reload either way: a move that failed after re-parenting has still
    // changed the tree, and the sidebar should show what the server holds.
    loadList()
  }

  // Drop onto a page: nest under it (middle) or place as a sibling before/after.
  // No-op if it would create a cycle (the server guards too).
  const onDropOnPage = async (e: DragEvent<HTMLDivElement>, target: WikiPage) => {
    e.preventDefault()
    e.stopPropagation()
    const id = dragId.current
    dragId.current = null
    const where = dropTarget?.where || 'inside'
    setDropTarget(null)
    if (!id) return
    try {
      await movePage(id, target, where)
    } catch (e) {
      reportError(e)
      // movePage reloads only on success; a half-done move needs it too.
      loadList()
    }
  }

  // Put page `id` before, after or inside `target`, as a drop does. Shared with
  // the keyboard reorder (Alt+Up / Alt+Down on a tree row) below.
  const movePage = async (id: string, target: WikiPage, where: DropWhere) => {
    if (id === target.id) return
    if (descendantIds(id, pages!).has(target.id)) return
    const dragged = pages?.find((p) => p.id === id)
    if (!dragged) return

    if (where === 'inside') {
      if ((dragged.parent_id || null) !== target.id) {
        await campaigns.updateWikiPage(campaignId, id, { parent_id: target.id })
      }
      loadList()
      return
    }

    // Sibling reorder: adopt the target's parent, then sit just before/after it.
    const newParent = target.parent_id || null
    if ((dragged.parent_id || null) !== newParent) {
      await campaigns.updateWikiPage(campaignId, id, { parent_id: newParent || '' })
    }
    const movedDragged = { ...dragged, parent_id: newParent }
    const order = flattenOrder((pid) => {
      const sibs = orderedSiblings(pages, pid).filter((p) => p.id !== id)
      if (pid !== newParent) return sibs
      const idx = sibs.findIndex((p) => p.id === target.id)
      const at = where === 'before' ? idx : idx + 1
      return [...sibs.slice(0, at), movedDragged, ...sibs.slice(at)]
    })
    await campaigns.reorderWikiPages(campaignId, order)
    loadList()
  }

  // The keyboard alternative to dragging a row: Alt+Up / Alt+Down swaps a page
  // with the sibling before or after it. Nesting is changed in the editor's
  // Parent field, which needs no drag either.
  const moveWithKeyboard = async (p: WikiPage, dir: -1 | 1) => {
    const sibs = orderedSiblings(pages, p.parent_id || null)
    const index = sibs.findIndex((s) => s.id === p.id)
    const target = sibs[index + dir]
    if (index === -1 || !target) return
    refocusAfterMove.current = p.id
    try {
      await movePage(p.id, target, dir < 0 ? 'before' : 'after')
    } catch (e) {
      refocusAfterMove.current = null
      reportError(e)
      loadList()
      return
    }
    setTreeStatus(
      t('a11y.campaignNotes.movedTo', {
        name: p.title,
        position: index + dir + 1,
        total: sibs.length,
      })
    )
  }

  return {
    dropTarget,
    setDropTarget,
    treeStatus,
    onPageDragStart,
    onPageDragOver,
    onDropOnRoot,
    onDropOnPage,
    moveWithKeyboard,
  }
}
