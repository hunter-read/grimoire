import { memo, type DragEvent, type MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { LuChevronRight, LuChevronDown } from 'react-icons/lu'
import Chip from './Chip'
import EntryIcon from './EntryIcon'
import UnreadableNameHelp from './UnreadableNameHelp'
import useLongPress from '../../hooks/useLongPress'
import useCoarsePointer from '../../hooks/useCoarsePointer'
import type { Schema } from '../../api'
import type { RowContextEvent } from './FilePane'

type BrowseEntry = Schema<'BrowseEntry'>

export interface FileRowProps {
  id?: string
  entry: BrowseEntry
  depth: number
  isOpen: boolean
  isSelected?: boolean
  isCursor?: boolean
  isDropTarget?: boolean
  /** Whether the folder holding the entry can be written, so it can be moved. */
  canMove: boolean
  height: number
  onToggleExpand: (path: string) => void
  onOpenFolder: (path: string) => void
  onSelect: (e: MouseEvent<HTMLDivElement>, entry: BrowseEntry) => void
  onContext: (e: RowContextEvent, entry: BrowseEntry) => void
  onDragStart: (e: DragEvent<HTMLDivElement>, entry: BrowseEntry) => void
  onDragOverRow: (e: DragEvent<HTMLDivElement>, entry: BrowseEntry, isOpen: boolean) => void
  onDragLeaveRow: (entry: BrowseEntry) => void
  onDropRow: (e: DragEvent<HTMLDivElement>, entry: BrowseEntry) => void
}

function formatSize(bytes: number | null | undefined): string {
  if (bytes == null) return ''
  const units = ['B', 'KB', 'MB', 'GB']
  let n = bytes
  let i = 0
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024
    i += 1
  }
  return `${n < 10 && i > 0 ? n.toFixed(1) : Math.round(n)} ${units[i]}`
}

/**
 * One row of the file tree.
 *
 * Split out and memoised because the tree is virtualised: scrolling changes
 * which rows exist, and without memoisation every surviving row would re-render
 * on each scroll frame. The props are deliberately flat primitives and stable
 * callbacks so the comparison is cheap and actually holds.
 */
function FileRow({
  id,
  entry,
  depth,
  isOpen,
  isSelected,
  isCursor,
  isDropTarget,
  canMove,
  height,
  onToggleExpand,
  onOpenFolder,
  onSelect,
  onContext,
  onDragStart,
  onDragOverRow,
  onDragLeaveRow,
  onDropRow,
}: FileRowProps) {
  const { t } = useTranslation()
  // Touch has no right mouse button, so a held finger stands in for one — every
  // action on a row lives behind this menu and was otherwise unreachable on a
  // phone or tablet.
  const longPress = useLongPress((e) => onContext(e, entry))
  // HTML5 drag and drop is a mouse gesture that touch browsers graft onto
  // press-and-hold — the same gesture the menu needs. With `draggable` set, the
  // browser starts its own drag partway through the hold and the menu never
  // opens, so on a touch device the drag is given up rather than the menu.
  // Nothing is lost: dragging between two panes was never usable with a finger,
  // and Move… in that menu does the same job.
  const touch = useCoarsePointer()
  // A name that is not valid UTF-8 (issue #547) reaches us with a placeholder
  // in its path, which names nothing on disk — so the row is shown but every
  // handler is withheld, and the "?" beside it says why.
  const locked = !!entry.unreadable_name
  // A linked entry cannot be moved (issue #978), nor one in a read-only folder,
  // so neither is dragged.
  const draggable = !touch && !entry.linked && canMove
  const handlers = locked
    ? {}
    : {
        ...longPress,
        draggable,
        onDragStart: (e: DragEvent<HTMLDivElement>) => onDragStart(e, entry),
        onDragOver: (e: DragEvent<HTMLDivElement>) => onDragOverRow(e, entry, isOpen),
        onDragLeave: () => onDragLeaveRow(entry),
        onDrop: (e: DragEvent<HTMLDivElement>) => onDropRow(e, entry),
        onClick: (e: MouseEvent<HTMLDivElement>) => onSelect(e, entry),
        // Double-click *enters* the folder, re-anchoring the pane to it; the
        // twisty expands in place. Two distinct intents, two distinct targets —
        // double-clicking to expand left the user with no way to drill in.
        onDoubleClick: () => entry.is_dir && onOpenFolder(entry.path),
        onContextMenu: (e: MouseEvent<HTMLDivElement>) => onContext(e, entry),
      }

  return (
    <div
      id={id}
      {...handlers}
      role="option"
      aria-selected={!!isSelected}
      aria-disabled={locked || undefined}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        height,
        boxSizing: 'border-box',
        padding: '0 10px',
        paddingLeft: 10 + depth * 16,
        fontSize: 13,
        cursor: locked || !draggable ? 'default' : 'grab',
        userSelect: 'none',
        // Suppress the browser's own long-press behaviours — the iOS callout
        // menu and the Android text selection — which would otherwise appear on
        // top of ours partway through the hold.
        WebkitTouchCallout: 'none',
        WebkitUserSelect: 'none',
        // Vertical scrolling is the only native touch gesture left on a row.
        // Naming it explicitly stops the browser from claiming the hold for a
        // drag, while keeping the tree scrollable with a finger.
        touchAction: touch ? 'pan-y' : undefined,
        background: isDropTarget || isSelected ? 'var(--bg-card-hover)' : 'transparent',
        // Three states share one outline slot. A drop target wins while a drag
        // is live; otherwise the cursor is drawn solid, so a row that is the
        // cursor but *not* selected — the result of Cmd+arrow — is still
        // visibly where the next keystroke will land.
        outline: isDropTarget
          ? '1px dashed var(--gold)'
          : isCursor
            ? '1px solid var(--gold)'
            : 'none',
        outlineOffset: -1,
        borderBottom: '1px solid var(--border-light)',
      }}
      title={entry.path}
      data-testid={`entry-${entry.name}`}
    >
      {/* Twisty. Folders get a real toggle; files get a spacer so names stay
          aligned with their siblings. */}
      {entry.is_dir && !locked ? (
        <button
          onClick={(e) => {
            e.stopPropagation()
            onToggleExpand(entry.path)
          }}
          aria-label={isOpen ? t('files.collapse') : t('files.expand')}
          aria-expanded={isOpen}
          data-testid={`twisty-${entry.name}`}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: 18,
            height: 18,
            padding: 0,
            border: 'none',
            background: 'transparent',
            color: 'var(--text-muted)',
            cursor: 'pointer',
            flexShrink: 0,
          }}
        >
          {isOpen ? <LuChevronDown size={14} /> : <LuChevronRight size={14} />}
        </button>
      ) : (
        <span style={{ width: 18, flexShrink: 0 }} />
      )}

      <span
        style={{
          color: entry.is_dir ? 'var(--gold)' : 'var(--text-muted)',
          display: 'flex',
          flexShrink: 0,
        }}
      >
        <EntryIcon entry={entry} />
      </span>
      <span
        style={{
          flex: 1,
          minWidth: 0,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          color: entry.is_missing || locked ? 'var(--text-muted)' : 'var(--text)',
        }}
      >
        {entry.name}
      </span>
      {locked && <UnreadableNameHelp />}

      {entry.container_kind && <Chip>{t(`files.kind.${entry.container_kind}`)}</Chip>}
      {/* Independent of container_kind: it marks what the images here are for
          (token-editor overlay art), not how the children relate. */}
      {entry.frames_container && <Chip tone="accent">{t('files.framesContainer')}</Chip>}
      {entry.nsfw && <Chip tone="danger">{t('files.nsfw')}</Chip>}
      {/* An indexed file carries metadata that a move must preserve; an
          unindexed one is invisible to the rest of the app. */}
      {!entry.is_dir && entry.record_id && <Chip tone="accent">{t('files.indexed')}</Chip>}
      {entry.is_missing && <Chip tone="danger">{t('files.missing')}</Chip>}
      {/* The link itself, not everything inside a linked folder: one badge on
          the row that explains the rest. */}
      {entry.link_target != null &&
        (entry.broken_link ? (
          <Chip tone="danger">
            <span title={t('files.linkTarget', { target: entry.link_target })}>
              {t('files.brokenLink')}
            </span>
          </Chip>
        ) : (
          <Chip>
            <span title={t('files.linkTarget', { target: entry.link_target })}>
              {t('files.link')}
            </span>
          </Chip>
        ))}

      <span style={{ color: 'var(--text-muted)', fontSize: 11, whiteSpace: 'nowrap' }}>
        {entry.is_dir
          ? t('files.itemCount', { count: entry.child_count ?? 0 })
          : formatSize(entry.size)}
      </span>
    </div>
  )
}

export default memo(FileRow)
