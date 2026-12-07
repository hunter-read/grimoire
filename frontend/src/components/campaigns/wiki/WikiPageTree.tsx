import { useTranslation } from 'react-i18next'
import type { Schema } from '../../../api'
import WikiTreeRow, { type WikiTreeRowShared } from './WikiTreeRow'
import { buildPageTree } from './wikiViewHelpers'
import { treeList } from './wikiViewStyles'

type WikiPage = Schema<'WikiPageListItem'>

interface WikiPageTreeProps {
  pages: WikiPage[]
  query: string
  fillHeight: number | null
  isOwner: boolean
  treeStatus: string
  onDropOnRoot: () => Promise<void>
  /** Shared by every row; the tree adds its own shape (children, ids). */
  rows: Omit<WikiTreeRowShared, 'childrenOf' | 'idSet'>
}

/**
 * The sidebar's scrolling page tree, or the flat list of title matches while a
 * search is typed, with the screen-reader hint and status for keyboard reorder.
 */
export default function WikiPageTree({
  pages,
  query,
  fillHeight,
  isOwner,
  treeStatus,
  onDropOnRoot,
  rows,
}: WikiPageTreeProps) {
  const { t } = useTranslation()
  const searching = !!query.trim()
  const matches = searching
    ? pages.filter((p) => p.title.toLowerCase().includes(query.trim().toLowerCase()))
    : pages
  const { childrenOf, idSet, roots } = buildPageTree(pages)
  const tree: WikiTreeRowShared = { ...rows, childrenOf, idSet }

  return (
    <>
      {/* The scrolling region. It owns the leftover height, so a long tree
          scrolls here rather than moving the note — and the scroll position
          survives selecting a different page, since this element stays
          mounted across the re-render. */}
      {/* Instructions for the keyboard reorder, read with each movable row. */}
      <p id="wiki-reorder-hint" className="sr-only">
        {t('a11y.campaignNotes.reorderHint')}
      </p>
      <div role="status" className="sr-only">
        {treeStatus}
      </div>
      <nav
        aria-label={t('a11y.campaignNotes.pageTree')}
        data-testid="wiki-page-tree"
        style={{
          flex: fillHeight ? '1 1 auto' : undefined,
          minHeight: 0,
          overflowY: fillHeight ? 'auto' : undefined,
          // Room for the row hover controls so they aren't clipped by the
          // scroll container's edge.
          paddingRight: fillHeight ? 2 : undefined,
        }}
      >
        {pages.length === 0 ? (
          <div style={{ fontSize: 13, color: 'var(--text-muted)', padding: '8px 4px' }}>
            {t('wiki.noPages')}
          </div>
        ) : (
          <ul
            role="list"
            // Dropping in the empty space below the tree moves a page to the root.
            onDragOver={isOwner ? (e) => e.preventDefault() : undefined}
            onDrop={isOwner ? () => void onDropOnRoot() : undefined}
            style={{
              ...treeList,
              // Fill the scroll area so the drop-to-root zone covers the empty
              // space under a short tree, as it did in the page-flow layout.
              minHeight: fillHeight ? '100%' : 40,
            }}
          >
            {searching
              ? matches.map((p) => <WikiTreeRow key={p.id} page={p} depth={0} flat tree={tree} />)
              : roots.map((p) => <WikiTreeRow key={p.id} page={p} depth={0} tree={tree} />)}
          </ul>
        )}
      </nav>
    </>
  )
}
