import { useState, useEffect, Fragment } from 'react'
import type { CSSProperties, MouseEvent as ReactMouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import {
  LuBookCopy,
  LuBookOpen,
  LuCheck,
  LuColumns2,
  LuDownload,
  LuEllipsisVertical,
  LuFile,
  LuFilePen,
  LuFileText,
  LuFolderInput,
  LuHeart,
  LuInfo,
  LuKeyboard,
  LuScissors,
  LuScroll,
  LuShare2,
  LuSun,
  LuTrash2,
} from 'react-icons/lu'
import { mediaUrl } from '../../api'
import type { Schema } from '../../api'
import type { IconType } from 'react-icons'
import type { LibraryChange } from '../../hooks/useFileActions'
import { useUISettings } from '../../context/UISettingsContext'
import useFileActions from '../../hooks/useFileActions'
import useAnchoredMenu from '../../hooks/useAnchoredMenu'
import useMenuKeyboard from '../../hooks/useMenuKeyboard'
import { useKeepAwakePref, wakeLockSupported } from '../../hooks/useKeepAwake'
import AddToCampaignModal from '../AddToCampaignModal'
import ShareLinkDialog from '../share/ShareLinkDialog'
import useCanShare from '../share/useCanShare'
import ReaderVariantItems from './ReaderVariantItems'

const MENU_WIDTH = 236

export type ReaderMode = 'page' | 'spread' | 'pdf'

/** Wraps a menu action so it also closes the menu. */
export type RunAction = (fn: () => void) => (e: ReactMouseEvent) => void

export interface ReaderMoreMenuProps {
  /** Left out until the book has loaded. */
  book?: Schema<'BookDetail'> | null
  bookId: string
  mode: ReaderMode
  /** The modes on offer here; when omitted, all three - or none on a phone. */
  modes?: readonly ReaderMode[]
  onModeChange: (mode: ReaderMode) => void
  spreadOffset: number
  onSpreadOffsetChange: (offset: number) => void
  joinSpread?: boolean
  onJoinSpreadChange?: (join: boolean) => void
  isMobilePhone: boolean
  isFavorite: boolean
  onToggleFavorite: () => void
  onShowDetails: () => void
  /** Left out for formats that cannot be exported. */
  onExport?: () => void
  onToggleShortcuts: () => void
  onFileChanged: (change: LibraryChange) => void
}

export const MODE_ITEMS: { key: ReaderMode; Icon: IconType }[] = [
  { key: 'page', Icon: LuFileText },
  { key: 'spread', Icon: LuColumns2 },
  { key: 'pdf', Icon: LuFile },
]

/**
 * The reader's overflow menu (kebab), holding everything that isn't reached on
 * every page turn: add to campaign, view details, favorite, the page/spread/PDF
 * mode switch, download, and the keyboard-shortcut overlay.
 *
 * Splitting these out of the toolbar leaves it with only the controls used while
 * actually reading — navigation, zoom, and the sidebar panels — so the page
 * position stays centred rather than being pushed around by a row of actions.
 *
 * File actions (move / rename / delete) are grouped last, behind a divider, for
 * an admin on a writable library — the same group, in the same order, as the
 * library views' kebab. Deleting the open book leaves the reader pointed at a
 * file that is gone, so `onFileChanged` is how the caller navigates away.
 *
 * Export (issue #207) sits beside Download: both take something out of the
 * book, one the whole file and the other chosen pages or cut-out areas. It is
 * omitted when the caller passes no `onExport` (formats it cannot export).
 *
 * The menu is portalled to document.body at fixed coordinates so it isn't
 * clipped by the toolbar, mirroring BookActionsMenu in the library views.
 */
export default function ReaderMoreMenu({
  book,
  bookId,
  mode,
  modes,
  onModeChange,
  spreadOffset,
  onSpreadOffsetChange,
  joinSpread = false,
  onJoinSpreadChange,
  isMobilePhone,
  isFavorite,
  onToggleFavorite,
  onShowDetails,
  onExport,
  onToggleShortcuts,
  onFileChanged,
}: ReaderMoreMenuProps) {
  const { t } = useTranslation()
  const { hide_campaigns } = useUISettings()
  // Without a list, a phone gets no switch: page view is all it used to have.
  const modeItems = modes
    ? MODE_ITEMS.filter(({ key }) => modes.includes(key))
    : isMobilePhone
      ? []
      : MODE_ITEMS
  const [open, setOpen] = useState(false)
  const [addToCampaign, setAddToCampaign] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [keepAwake, setKeepAwake] = useKeepAwakePref()
  const canShare = useCanShare()
  const fileActions = useFileActions({ onChanged: onFileChanged })
  const knowsFile = Boolean(book?.relative_path)
  const showFileActions = fileActions.available && knowsFile
  // Offered on a read-only library too: the default remove drops only the
  // record, which is the one form of cleanup a read-only mount still allows.
  const showRemove = fileActions.canRemove && knowsFile
  const {
    triggerRef,
    panelRef: menuRef,
    style: menuStyle,
  } = useAnchoredMenu(open, { width: MENU_WIDTH })
  // Portaled to <body>, so without this the items are out of Tab's reach.
  useMenuKeyboard(open, menuRef, triggerRef, () => setOpen(false))

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (
        triggerRef.current?.contains(e.target as Node) ||
        menuRef.current?.contains(e.target as Node)
      )
        return
      setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, triggerRef, menuRef])

  const itemStyle: CSSProperties = {
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    width: '100%',
    padding: '9px 12px',
    background: 'none',
    border: 'none',
    cursor: 'pointer',
    fontSize: 13,
    color: 'var(--text)',
    textAlign: 'left',
  }

  const dividerStyle: CSSProperties = { height: 1, background: 'var(--border)', margin: '4px 0' }

  const run: RunAction = (fn) => (e) => {
    e.stopPropagation()
    setOpen(false)
    fn()
  }

  return (
    <>
      <button
        ref={triggerRef}
        onClick={(e) => {
          e.stopPropagation()
          setOpen((o) => !o)
        }}
        aria-label={t('bookActions.menu')}
        aria-haspopup="menu"
        aria-expanded={open}
        title={t('bookActions.menu')}
        style={{
          background: 'var(--bg-card)',
          border: '1px solid var(--border)',
          borderRadius: 4,
          cursor: 'pointer',
          display: 'flex',
          alignItems: 'center',
          padding: '5px 8px',
          color: open ? 'var(--gold)' : 'var(--text-dim)',
        }}
      >
        <LuEllipsisVertical size={15} aria-hidden="true" />
      </button>

      {open &&
        createPortal(
          <div
            ref={menuRef}
            role="menu"
            onClick={(e) => e.stopPropagation()}
            style={{
              ...menuStyle,
              zIndex: 2000,
              padding: '4px 0',
              borderRadius: 8,
              background: 'var(--bg-panel)',
              border: '1px solid var(--border)',
              boxShadow: '0 6px 20px var(--shadow)',
              // Clips the square-cornered first/last items to the panel's
              // radius. Horizontal only: `overflow: hidden` would override the
              // vertical scrolling the hook sets on an over-tall menu.
              overflowX: 'hidden',
            }}
          >
            {!hide_campaigns && (
              <button role="menuitem" onClick={run(() => setAddToCampaign(true))} style={itemStyle}>
                <LuScroll size={15} aria-hidden="true" />
                {t('resources.addToCampaign')}
              </button>
            )}
            {(book?.variants || []).length > 0 && (
              <ReaderVariantItems
                // Only reached once the book has loaded: it is what has variants.
                book={book!}
                bookId={bookId}
                itemStyle={itemStyle}
                dividerStyle={dividerStyle}
                run={run}
              />
            )}

            {canShare && (
              <button role="menuitem" onClick={run(() => setSharing(true))} style={itemStyle}>
                <LuShare2 size={15} aria-hidden="true" />
                {t('share.button')}
              </button>
            )}

            <button role="menuitem" onClick={run(onShowDetails)} style={itemStyle}>
              <LuInfo size={15} aria-hidden="true" />
              {t('bookActions.details')}
            </button>

            <button
              role="menuitem"
              onClick={run(onToggleFavorite)}
              style={{ ...itemStyle, color: isFavorite ? 'var(--gold)' : 'var(--text)' }}
            >
              <LuHeart
                size={15}
                aria-hidden="true"
                fill={isFavorite ? 'var(--gold)' : 'none'}
                style={{ flexShrink: 0 }}
              />
              {isFavorite ? t('reader.removeFromFavorites') : t('reader.addToFavorites')}
            </button>

            {/* Keep the screen on (issue #1092), the setting from Preferences
                in reach while reading. Leaves the menu open, as a checkbox
                you flip and see. Only where the browser can do it. */}
            {wakeLockSupported() && (
              <button
                role="menuitemcheckbox"
                aria-checked={keepAwake}
                onClick={(e) => {
                  e.stopPropagation()
                  setKeepAwake(!keepAwake)
                }}
                style={{ ...itemStyle, color: keepAwake ? 'var(--gold)' : 'var(--text)' }}
              >
                <LuSun size={15} aria-hidden="true" />
                <span style={{ flex: 1 }}>{t('reader.keepAwake')}</span>
                {keepAwake && <LuCheck size={14} aria-hidden="true" />}
              </button>
            )}

            {/* Mode switch — only the modes on offer, and none at all when
                there is just the one to pick. */}
            {modeItems.length > 1 && (
              <>
                <div style={dividerStyle} />
                {modeItems.map(({ key, Icon }) => (
                  <Fragment key={key}>
                    <button
                      role="menuitemradio"
                      aria-checked={mode === key}
                      onClick={run(() => onModeChange(key))}
                      style={{ ...itemStyle, color: mode === key ? 'var(--gold)' : 'var(--text)' }}
                    >
                      <Icon size={15} aria-hidden="true" />
                      <span style={{ flex: 1 }}>{t(`reader.${key}`)}</span>
                      {mode === key && <LuCheck size={14} aria-hidden="true" />}
                    </button>

                    {/* Cover pairing — a sub-option of spread, so it is indented
                        directly beneath it and only while spread is selected.
                        Unlike the other items this leaves the menu open: it is
                        the one choice you want to flip and see the result of. */}
                    {key === 'spread' && mode === 'spread' && (
                      <button
                        role="menuitemcheckbox"
                        aria-checked={spreadOffset === 1}
                        onClick={(e) => {
                          e.stopPropagation()
                          onSpreadOffsetChange(spreadOffset === 0 ? 1 : 0)
                        }}
                        style={{
                          ...itemStyle,
                          paddingLeft: 34,
                          fontSize: 12,
                          color: spreadOffset === 1 ? 'var(--gold)' : 'var(--text-dim)',
                        }}
                      >
                        <LuBookCopy size={14} aria-hidden="true" />
                        <span style={{ flex: 1 }}>{t('reader.spreadPairCover')}</span>
                        {spreadOffset === 1 && <LuCheck size={13} aria-hidden="true" />}
                      </button>
                    )}
                    {/* Join pages (issue #588): the pair as one image, no gap.
                        Leaves the menu open, like cover pairing above. */}
                    {key === 'spread' && mode === 'spread' && onJoinSpreadChange && (
                      <button
                        role="menuitemcheckbox"
                        aria-checked={joinSpread}
                        onClick={(e) => {
                          e.stopPropagation()
                          onJoinSpreadChange(!joinSpread)
                        }}
                        style={{
                          ...itemStyle,
                          paddingLeft: 34,
                          fontSize: 12,
                          color: joinSpread ? 'var(--gold)' : 'var(--text-dim)',
                        }}
                      >
                        <LuBookOpen size={14} aria-hidden="true" />
                        <span style={{ flex: 1 }}>{t('reader.spreadJoinPages')}</span>
                        {joinSpread && <LuCheck size={13} aria-hidden="true" />}
                      </button>
                    )}
                  </Fragment>
                ))}
                <div style={dividerStyle} />
              </>
            )}

            <a
              role="menuitem"
              href={mediaUrl(`/books/${bookId}/file`)}
              download
              onClick={() => setOpen(false)}
              style={{ ...itemStyle, textDecoration: 'none' }}
            >
              <LuDownload size={15} aria-hidden="true" />
              {t('reader.downloadFile')}
            </a>

            {onExport && (
              <button role="menuitem" onClick={run(onExport)} style={itemStyle}>
                <LuScissors size={15} aria-hidden="true" />
                {t('pageExport.menuItem')}
              </button>
            )}

            <button role="menuitem" onClick={run(onToggleShortcuts)} style={itemStyle}>
              <LuKeyboard size={15} aria-hidden="true" />
              {t('reader.keyboardShortcuts')}
            </button>

            {(showFileActions || showRemove) && <div style={dividerStyle} role="separator" />}
            {showFileActions && (
              <>
                <button
                  role="menuitem"
                  data-testid="reader-move-file"
                  onClick={run(() => fileActions.move(book))}
                  style={itemStyle}
                >
                  <LuFolderInput size={15} aria-hidden="true" />
                  {fileActions.labels.move}
                </button>
                <button
                  role="menuitem"
                  data-testid="reader-rename-file"
                  onClick={run(() => fileActions.rename(book))}
                  style={itemStyle}
                >
                  <LuFilePen size={15} aria-hidden="true" />
                  {fileActions.labels.rename}
                </button>
              </>
            )}
            {showRemove && (
              <button
                role="menuitem"
                data-testid="reader-delete-file"
                onClick={run(() => fileActions.remove(book))}
                style={{ ...itemStyle, color: 'var(--danger)' }}
              >
                <LuTrash2 size={15} aria-hidden="true" />
                {fileActions.labels.remove}
              </button>
            )}
          </div>,
          document.body
        )}

      {/* Outside the menu so the dialogs survive it closing on click. */}
      {fileActions.modals}

      {sharing && (
        <ShareLinkDialog
          resourceType="book"
          resourceId={bookId}
          title={book?.title}
          onClose={() => setSharing(false)}
        />
      )}

      {/* Rendered outside the menu so it survives the menu closing on click. */}
      {addToCampaign && (
        <AddToCampaignModal
          items={[{ resource_type: 'book', resource_id: bookId }]}
          onClose={() => setAddToCampaign(false)}
          onAdded={() => setAddToCampaign(false)}
        />
      )}
    </>
  )
}
