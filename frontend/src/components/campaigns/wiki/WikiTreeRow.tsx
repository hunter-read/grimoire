import type { Dispatch, DragEvent, SetStateAction } from 'react'
import { Link } from 'react-router-dom'
import {
  LuPlus,
  LuFileText,
  LuChevronRight,
  LuChevronDown,
  LuEyeOff,
  LuEye,
  LuMap,
} from 'react-icons/lu'
import type { Schema } from '../../../api'
import type { Translate } from '../../../i18n'
import IconPicker from '../IconPicker'
import { CampaignIcon } from '../campaignIcons'
import { resolveIconColor } from '../iconColors'
import RowVisibilityControl from '../RowVisibilityControl'
import { treeList } from './wikiViewStyles'
import type { DropWhere } from './wikiViewHelpers'

type WikiPage = Schema<'WikiPageListItem'>

/** What every row of one tree render shares: its state and its handlers. */
export interface WikiTreeRowShared {
  t: Translate
  isOwner: boolean
  isSharedCampaign: boolean
  selectedId: string | null
  creating: boolean
  childrenOf: Record<string, WikiPage[]>
  idSet: Set<string>
  collapsed: Set<string>
  toggleCollapse: (id: string) => void
  multiSelecting: boolean
  selectedIds: Set<string>
  dropTarget: { id: string; where: DropWhere } | null
  setDropTarget: Dispatch<SetStateAction<{ id: string; where: DropWhere } | null>>
  hoveredRow: string | null
  setHoveredRow: Dispatch<SetStateAction<string | null>>
  noteHref: (id: string) => string
  onPageDragStart: (e: DragEvent<HTMLDivElement>, id: string) => void
  onPageDragOver: (e: DragEvent<HTMLDivElement>, target: WikiPage) => void
  onDropOnPage: (e: DragEvent<HTMLDivElement>, target: WikiPage) => Promise<void>
  moveWithKeyboard: (p: WikiPage, dir: -1 | 1) => Promise<void>
  changeIcon: (pageId: string, icon: string | null) => void
  changeIconColor: (pageId: string, iconColor: string | null) => void
  changePageVisibility: (pageId: string, visibility: string) => Promise<void>
  toggleHidden: (p: Pick<WikiPage, 'id' | 'is_hidden'>) => Promise<void>
  toggleSelected: (id: string) => void
  clearSelection: () => void
  mayLeave: () => boolean
  setCreating: Dispatch<SetStateAction<boolean>>
  startCreate: (parentId?: string, pageType?: string) => void
}

interface WikiTreeRowProps {
  page: WikiPage
  depth: number
  /** The flat search view: nesting and chevrons are suppressed. */
  flat?: boolean
  tree: WikiTreeRowShared
}

/** One page in the sidebar tree, with its subpages nested below it. */
export default function WikiTreeRow({ page: p, depth, flat = false, tree }: WikiTreeRowProps) {
  const {
    t,
    isOwner,
    isSharedCampaign,
    selectedId,
    creating,
    childrenOf,
    idSet,
    collapsed,
    toggleCollapse,
    multiSelecting,
    selectedIds,
    dropTarget,
    setDropTarget,
    hoveredRow,
    setHoveredRow,
    noteHref,
    onPageDragStart,
    onPageDragOver,
    onDropOnPage,
    moveWithKeyboard,
    changeIcon,
    changeIconColor,
    changePageVisibility,
    toggleHidden,
    toggleSelected,
    clearSelection,
    mayLeave,
    setCreating,
    startCreate,
  } = tree
  const active = p.id === selectedId && !creating
  // In the flat search view, nesting and chevrons are suppressed.
  const kids = flat ? [] : (childrenOf[p.id] || []).filter((c) => idSet.has(c.id))
  const hasKids = kids.length > 0
  const isCollapsed = collapsed.has(p.id)
  // Reordering is a write, so it follows edit permission rather than campaign
  // ownership — a player may rearrange their own notes and any public one.
  // Only applies in the nested tree, not the flattened search view, and is
  // suspended while a multiselect is active so a drag can't fight the
  // selection.
  const canDrag = p.can_edit && !flat && !multiSelecting
  const indicator = dropTarget?.id === p.id ? dropTarget.where : null
  const hovered = hoveredRow === p.id
  const selected = selectedIds.has(p.id)
  // Restricted pages read slightly dimmer than fully-visible ones, so limited
  // access is legible without relying on the icon's colour. A hidden note (only
  // on screen when "Hidden" is toggled on) is dimmer still.
  // Dimming marks a page as *less visible than its neighbours*, which only
  // says anything when the levels differ. In a personal campaign every page is
  // author-only, so this would dim the entire tree for no information.
  const restricted = isSharedCampaign && p.visibility !== 'group'
  return (
    <li>
      <div
        draggable={canDrag}
        onDragStart={(e) => onPageDragStart(e, p.id)}
        onDragOver={canDrag ? (e) => onPageDragOver(e, p) : undefined}
        onDragLeave={canDrag ? () => setDropTarget(null) : undefined}
        onDrop={canDrag ? (e) => void onDropOnPage(e, p) : undefined}
        onMouseEnter={() => setHoveredRow(p.id)}
        onMouseLeave={() => setHoveredRow((id) => (id === p.id ? null : id))}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 6,
          width: '100%',
          padding: '7px 10px',
          paddingLeft: 10 + depth * 14,
          // A multiselected row is highlighted in gold so the selection reads
          // as a distinct state from the single open note.
          background: selected
            ? 'var(--bg-card-hover)'
            : indicator === 'inside' || active
              ? 'var(--bg-card)'
              : 'transparent',
          borderLeft: selected
            ? '1px solid var(--gold)'
            : active
              ? '1px solid var(--border)'
              : '1px solid transparent',
          borderRight: selected
            ? '1px solid var(--gold)'
            : active
              ? '1px solid var(--border)'
              : '1px solid transparent',
          borderTop:
            indicator === 'before'
              ? '2px solid var(--gold)'
              : selected
                ? '1px solid var(--gold)'
                : active
                  ? '1px solid var(--border)'
                  : '1px solid transparent',
          borderBottom:
            indicator === 'after'
              ? '2px solid var(--gold)'
              : selected
                ? '1px solid var(--gold)'
                : active
                  ? '1px solid var(--border)'
                  : '1px solid transparent',
          borderRadius: 8,
          color: active || selected ? 'var(--text)' : 'var(--text-dim)',
          // A hidden note stays legible but visibly set aside.
          opacity: p.is_hidden ? 0.55 : 1,
          cursor: canDrag ? 'grab' : 'pointer',
          fontSize: 13,
          boxSizing: 'border-box',
        }}
      >
        {/* Expand/collapse chevron, or a spacer to keep rows aligned. */}
        {hasKids ? (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              toggleCollapse(p.id)
            }}
            // Named for the page whose subpages it shows; the state is said
            // once, by aria-expanded.
            aria-label={t('a11y.campaignNotes.subpagesOf', { title: p.title })}
            aria-expanded={!isCollapsed}
            style={{
              flexShrink: 0,
              display: 'inline-flex',
              background: 'none',
              border: 'none',
              padding: 0,
              cursor: 'pointer',
              color: 'var(--text-muted)',
            }}
          >
            {isCollapsed ? <LuChevronRight size={13} /> : <LuChevronDown size={13} />}
          </button>
        ) : (
          <span style={{ flexShrink: 0, width: 13 }} aria-hidden="true" />
        )}
        {/* The icon is its own popover control on editable rows; the wrapper is
            non-draggable and stops propagation so grabbing or clicking the icon
            doesn't start a drag or select the row. */}
        {p.can_edit ? (
          <div
            draggable={false}
            onDragStart={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => e.stopPropagation()}
            style={{ flexShrink: 0, display: 'inline-flex' }}
          >
            <IconPicker
              value={p.icon}
              onChange={(icon) => changeIcon(p.id, icon)}
              color={p.icon_color}
              onColorChange={(c) => changeIconColor(p.id, c)}
              fallback={
                p.page_type === 'map' ? (
                  <LuMap size={14} aria-hidden="true" />
                ) : (
                  <LuFileText size={14} aria-hidden="true" />
                )
              }
              ariaLabel={t('wiki.iconLabel')}
              compact
            />
          </div>
        ) : (
          <CampaignIcon
            name={p.icon}
            fallback={p.page_type === 'map' ? LuMap : LuFileText}
            size={12}
            style={{ flexShrink: 0, color: resolveIconColor(p.icon_color) }}
          />
        )}
        {/* A real link (selecting a note is a `?note=` URL change), so middle
            click opens it in a new tab (issue #313). `replace` matches
            setSelectedId, so browsing notes doesn't pile up history. A plain
            click also abandons any in-progress create.

            Ctrl/Cmd-click is claimed for multiselect, which costs the
            open-in-new-tab shortcut on this control — middle click still does
            it, and the selection is what that modifier is for in a list like
            this. */}
        <Link
          to={noteHref(p.id)}
          replace
          data-wiki-page-link={p.id}
          aria-current={active ? 'page' : undefined}
          aria-describedby={canDrag ? 'wiki-reorder-hint' : undefined}
          onKeyDown={
            canDrag
              ? (e) => {
                  if (!e.altKey || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return
                  e.preventDefault()
                  void moveWithKeyboard(p, e.key === 'ArrowUp' ? -1 : 1)
                }
              : undefined
          }
          onClick={(e) => {
            if (e.metaKey || e.ctrlKey) {
              e.preventDefault()
              toggleSelected(p.id)
              return
            }
            // A plain click in multiselect mode leaves it, so the user isn't
            // stuck having to find the Clear button.
            if (multiSelecting) clearSelection()
            // The new page being written, already saved: its link goes nowhere,
            // so this click is what closes the editor.
            if (creating && p.id === selectedId && !mayLeave()) {
              e.preventDefault()
              return
            }
            setCreating(false)
          }}
          style={{
            flex: 1,
            minWidth: 0,
            textAlign: 'left',
            color: 'inherit',
            opacity: restricted && !active ? 0.72 : 1,
            cursor: 'pointer',
            font: 'inherit',
            textDecoration: 'none',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {p.title}
        </Link>
        {/* Adding a subpage writes under this one, so it needs write access to
            it — the server enforces the same rule (issue #232). */}
        {p.can_edit && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              startCreate(p.id)
            }}
            onFocus={() => setHoveredRow(p.id)}
            aria-label={t('a11y.campaignNotes.addSubpageTo', { title: p.title })}
            title={t('wiki.addSubpage')}
            className="reveal-on-focus"
            style={{
              flexShrink: 0,
              display: 'inline-flex',
              background: 'none',
              border: 'none',
              padding: 0,
              cursor: 'pointer',
              color: 'var(--text-muted)',
              // Hover-only, to keep the resting list uncluttered. Kept in the
              // layout (not unmounted) so rows don't reflow on hover.
              opacity: hovered ? 1 : 0,
              transition: 'opacity 120ms ease',
            }}
          >
            <LuPlus size={13} />
          </button>
        )}
        {/* Hide/unhide — available on every note the user can see, since it
            only affects their own view. Hover-only like the add button. Absent
            in a personal campaign, where the only notes to hide are your own
            and deleting already covers that. */}
        {isSharedCampaign && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              void toggleHidden(p)
            }}
            onFocus={() => setHoveredRow(p.id)}
            aria-label={`${t(p.is_hidden ? 'wiki.unhide' : 'wiki.hide')}: ${p.title}`}
            title={t(p.is_hidden ? 'wiki.unhideTitle' : 'wiki.hideTitle')}
            className="reveal-on-focus"
            style={{
              flexShrink: 0,
              display: 'inline-flex',
              background: 'none',
              border: 'none',
              padding: 0,
              cursor: 'pointer',
              color: 'var(--text-muted)',
              opacity: hovered || p.is_hidden ? 1 : 0,
              transition: 'opacity 120ms ease',
            }}
          >
            {p.is_hidden ? <LuEye size={13} /> : <LuEyeOff size={13} />}
          </button>
        )}
        {/* Visibility lives at the far right of the row. */}
        {/* The author-only level only ever appears on your own pages — that's
            what it means — so the label follows whether *you* are the GM.
            Absent entirely in a personal campaign, where there is nobody to
            distinguish a level from. */}
        {isSharedCampaign && (
          <RowVisibilityControl
            visibility={p.visibility}
            isMine={p.can_classify}
            authorIsGm={isOwner}
            rowHovered={hovered}
            onSetVisibility={(v: string) => void changePageVisibility(p.id, v)}
          />
        )}
      </div>
      {hasKids && !isCollapsed && (
        <ul role="list" style={{ ...treeList, marginTop: 2 }}>
          {kids.map((c) => (
            <WikiTreeRow key={c.id} page={c} depth={depth + 1} tree={tree} />
          ))}
        </ul>
      )}
    </li>
  )
}
