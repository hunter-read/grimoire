import { useRef, useState } from 'react'
import type { KeyboardEvent, MouseEvent } from 'react'
import { useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuChevronRight, LuFileArchive, LuFileText, LuHeart, LuCheck, LuInfo } from 'react-icons/lu'
import { bookThumbUrl, mediaUrl } from '../../api'
import type { Schema } from '../../api'
import { CATEGORY_ICONS, isArchiveBook } from '../../constants'
import { useFavorites } from '../../context/FavoritesContext'
import useAsyncAction from '../../hooks/useAsyncAction'
import { getBookPrefs } from '../../hooks/useBookPrefs'
import FavoriteButton from '../FavoriteButton'
import LazyImg from '../LazyImg'
import CardLink from '../CardLink'
import LinkableTag from '../LinkableTag'
import { displayLabel } from '../tagStyle'
import BookActionsMenu from './BookActionsMenu'
import RecentlyAddedBadge from '../RecentlyAddedBadge'
import LinkedBookBadge from './LinkedBookBadge'

// The list row's compact gold tag chip.
const rowTagStyle = {
  fontSize: 11,
  fontWeight: 'normal',
  padding: '1px 7px',
  borderRadius: 8,
  margin: 0,
  background: 'color-mix(in srgb, var(--gold) 12%, transparent)',
  border: '1px solid var(--gold-dim)',
  color: 'var(--gold)',
}

/**
 * A single book entry. Renders as a list row by default; pass `card` or
 * `compact` for the grid layouts used by the books page view-mode toggle.
 *
 * `bulkMode` shows a selection checkbox and suppresses the per-item actions.
 *
 * A click opens the book, so when `onDetails` is passed its details get an
 * always-visible ⓘ button rather than living only in the ⋮ menu (issue #447).
 *
 * Right-clicking the row or card opens that same ⋮ menu at the cursor (issue
 * #487); `rowRef` is what the menu listens on.
 */
/** The modifier keys held on a bulk-mode toggle, for range and add-to selection. */
export interface ToggleMods {
  shift: boolean
  meta: boolean
}

export interface BookRowProps {
  book: Schema<'BookOut'>
  /** Opens the metadata editor; passed only for gm/admin. */
  onEdit?: (() => void) | null
  onDetails?: (() => void) | null
  editing?: boolean
  bulkMode?: boolean
  selected?: boolean
  /** Toggles selection; called only in bulk mode, which always passes it. */
  onToggle?: (mods: ToggleMods) => void
  card?: boolean
  compact?: boolean
}

export default function BookRow({
  book,
  onEdit,
  onDetails,
  editing,
  bulkMode,
  selected,
  onToggle,
  card,
  compact,
}: BookRowProps) {
  const { t } = useTranslation()
  const location = useLocation()
  const [hovered, setHovered] = useState(false)
  const rowRef = useRef<HTMLDivElement>(null)
  const { isFavorite, toggleFavorite } = useFavorites()
  const { run: runFavorite, error: favoriteError } = useAsyncAction()
  const isArchive = isArchiveBook(book)
  const CatIcon = isArchive ? LuFileArchive : CATEGORY_ICONS[book.category as string] || LuFileText

  const lastPage = getBookPrefs(book.id).page || 0
  const progress =
    (book.page_count ?? 0) > 0 && lastPage > 1 ? Math.min(lastPage / book.page_count!, 1) : 0
  const fav = isFavorite('book', book.id)

  // Outside bulk mode the row is a real link (a CardLink overlay), so middle
  // click and ctrl/cmd-click open the reader in a new tab (issue #313).
  // Archives have no reader view, so their link is a download anchor instead.
  // Bulk mode claims the modifier keys for range select, so there the row stays
  // a toggle button.
  const toggle = (e: MouseEvent | KeyboardEvent) =>
    onToggle!({ shift: e.shiftKey, meta: e.metaKey || e.ctrlKey })
  const buttonProps = bulkMode
    ? {
        onClick: toggle,
        onKeyDown: (e: KeyboardEvent) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            toggle(e)
          }
        },
        role: 'button',
        tabIndex: 0,
        // In bulk mode the row selects, it does not open - say so.
        'aria-label': t('bulk.selectItem', { name: book.title }),
        'aria-pressed': selected,
      }
    : {}
  const cardLink =
    !bulkMode &&
    (isArchive ? (
      <CardLink
        href={mediaUrl(`/books/${book.id}/file`)}
        download={book.filename || ''}
        label={t('bookRow.openBook', { title: book.title })}
      />
    ) : (
      <CardLink
        to={`/library/book/${book.id}`}
        // Must stay render-fresh — don't memoize this card (see CardLink).
        state={{ from: location.pathname }}
        label={t('bookRow.openBook', { title: book.title })}
      />
    ))

  // One click to the details view, beside the favorite heart.
  const detailsButton = onDetails && (
    <button
      onClick={(e) => {
        e.stopPropagation()
        onDetails()
      }}
      aria-label={t('a11y.bookDetails', { title: book.title })}
      title={t('bookActions.details')}
      style={{
        background: 'none',
        border: 'none',
        cursor: 'pointer',
        display: 'flex',
        padding: '6px',
        color: 'var(--text-muted)',
      }}
    >
      <LuInfo size={16} aria-hidden="true" />
    </button>
  )

  // Overlaid checkbox shown over thumbnails in the grid layouts.
  const overlayCheckbox = bulkMode && (
    <div
      aria-hidden="true"
      style={{
        position: 'absolute',
        top: 8,
        left: 8,
        zIndex: 2,
        width: 20,
        height: 20,
        borderRadius: 4,
        background: selected ? 'var(--gold)' : 'var(--bg-input)',
        border: selected ? 'none' : '2px solid var(--border-control)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        boxShadow: '0 1px 4px var(--shadow)',
      }}
    >
      {selected && <LuCheck size={12} color="var(--bg-deep)" strokeWidth={3} />}
    </div>
  )

  // List-layout end actions: the always-visible favorite heart and details
  // button, followed by the consolidated actions menu (edit / download /
  // re-scan · re-OCR). Those two are deliberately prominent; the rest live in
  // the kebab menu (issues #217, #447).
  const listActions = () => (
    // Positioned so the action buttons paint above the CardLink overlay.
    <div
      style={{ display: 'flex', gap: 2, alignItems: 'center', flexShrink: 0, position: 'relative' }}
    >
      <button
        onClick={(e) => {
          e.stopPropagation()
          void runFavorite(() => toggleFavorite('book', book.id))
        }}
        // A failed toggle leaves the heart as it was; the tint and title say why.
        title={favoriteError || undefined}
        aria-label={t(fav ? 'a11y.removeFromFavorites' : 'a11y.addToFavorites', {
          name: book.title,
        })}
        style={{
          background: 'none',
          border: 'none',
          cursor: 'pointer',
          display: 'flex',
          padding: '6px',
        }}
      >
        <LuHeart
          size={16}
          aria-hidden="true"
          color={fav ? 'var(--gold)' : 'var(--text-muted)'}
          fill={fav ? 'var(--gold)' : 'none'}
          stroke={favoriteError ? 'var(--danger)' : 'currentColor'}
        />
      </button>
      {favoriteError && (
        <span className="sr-only" role="alert">
          {favoriteError}
        </span>
      )}
      {detailsButton}
      <BookActionsMenu
        book={book}
        onEdit={onEdit}
        onDetails={onDetails}
        editing={editing}
        contextTarget={rowRef}
      />
    </div>
  )

  // ----- Grid layouts (card / compact) -----
  if (card || compact) {
    const thumbHeight = compact ? 110 : 160
    return (
      <div
        ref={rowRef}
        {...buttonProps}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        style={{
          display: 'flex',
          flexDirection: 'column',
          background: selected ? 'var(--bg-card-hover)' : 'var(--bg-card)',
          border: selected ? '1px solid var(--gold-dim)' : '1px solid var(--border)',
          borderRadius: 8,
          cursor: bulkMode ? 'default' : 'pointer',
          transition: 'border-color 0.15s, background 0.15s',
          position: 'relative',
          overflow: 'hidden',
        }}
        onMouseOver={(e) => {
          if (!bulkMode && !selected) e.currentTarget.style.borderColor = 'var(--border-light)'
        }}
        onMouseOut={(e) => {
          if (!selected) e.currentTarget.style.borderColor = 'var(--border)'
        }}
      >
        {cardLink}
        {overlayCheckbox}
        {!bulkMode && (
          <FavoriteButton type="book" id={book.id} name={book.title} cardHovered={hovered} />
        )}
        <div
          style={{
            width: '100%',
            height: thumbHeight,
            background: 'var(--bg-deep)',
            flexShrink: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          {book.has_thumbnail ? (
            <LazyImg
              src={bookThumbUrl(book.id, book.cover_version)}
              alt=""
              style={{ width: '100%', height: '100%', objectFit: 'cover' }}
            />
          ) : (
            <CatIcon size={28} color="var(--text-muted)" style={{ opacity: 0.4 }} />
          )}
          {progress > 0 && (
            <div
              style={{
                position: 'absolute',
                bottom: 0,
                left: 0,
                right: 0,
                height: 2,
                background: 'var(--bg-deep)',
              }}
            >
              <div
                style={{
                  width: `${progress * 100}%`,
                  height: '100%',
                  background: 'var(--gold-dim)',
                }}
              />
            </div>
          )}
        </div>
        <div style={{ padding: compact ? '8px 10px' : '10px 12px', minWidth: 0 }}>
          <div
            style={{
              fontSize: compact ? 13 : 15,
              fontWeight: 500,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            <RecentlyAddedBadge addedAt={book.added_at} />
            {book.title}
          </div>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              marginTop: 4,
              gap: 6,
            }}
          >
            <span
              style={{
                fontSize: 12,
                color: 'var(--text-muted)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {(book.page_count ?? 0) > 0 ? t('bookRow.pages', { count: book.page_count }) : ' '}
            </span>
            <LinkedBookBadge book={book} small />
            {(book.variant_count ?? 0) > 0 && (
              // The grid card has no badge strip, so this rides alongside the
              // page count rather than introducing a whole new row.
              <span
                title={t('variants.otherVersions')}
                style={{
                  fontSize: 10,
                  padding: '0 5px',
                  borderRadius: 7,
                  flexShrink: 0,
                  color: 'var(--variant)',
                  background: 'rgba(79,209,197,0.12)',
                  border: '1px solid rgba(79,209,197,0.35)',
                }}
              >
                {t('variants.badge', { count: book.variant_count! + 1 })}
              </span>
            )}
            {!bulkMode && (
              // Positioned so the menu trigger paints above the CardLink overlay.
              <div style={{ position: 'relative', display: 'flex' }}>
                {detailsButton}
                <BookActionsMenu
                  book={book}
                  onEdit={onEdit}
                  onDetails={onDetails}
                  editing={editing}
                  contextTarget={rowRef}
                />
              </div>
            )}
          </div>
          {/* Genres on full cards only (not compact). */}
          {!compact && (book.genres || []).length > 0 && (
            <div
              style={{
                fontSize: 11,
                color: 'var(--green, #5a9a5a)',
                marginTop: 3,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {(book.genres || []).slice(0, 3).join(', ')}
            </div>
          )}
        </div>
      </div>
    )
  }

  // ----- List layout (default) -----
  return (
    // Laid out by the .book-row rules in index.css, which rearrange it on a
    // phone held upright (issue #805).
    <div
      ref={rowRef}
      {...buttonProps}
      className="book-row"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        background: hovered ? 'var(--bg-card-hover)' : 'var(--bg-card)',
        border: '1px solid var(--border)',
        borderRadius: 8,
        cursor: 'pointer',
        transition: 'background 0.15s',
        position: 'relative',
        overflow: 'hidden',
      }}
    >
      {cardLink}
      {/* Reading progress bar at bottom of card */}
      {progress > 0 && (
        <div
          style={{
            position: 'absolute',
            bottom: 0,
            left: 0,
            right: 0,
            height: 2,
            background: 'var(--bg-deep)',
          }}
        >
          <div
            style={{
              width: `${progress * 100}%`,
              height: '100%',
              background: 'var(--gold-dim)',
              transition: 'width 0.3s',
            }}
          />
        </div>
      )}

      {bulkMode && (
        <div
          aria-hidden="true"
          className="book-row__check"
          style={{
            width: 20,
            height: 20,
            flexShrink: 0,
            borderRadius: 5,
            border: `2px solid ${selected ? 'var(--gold)' : 'var(--text-muted)'}`,
            background: selected ? 'var(--gold)' : 'transparent',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          {selected && <LuCheck size={13} color="var(--bg-deep)" strokeWidth={3} />}
        </div>
      )}

      <div
        className="book-row__cover"
        style={{
          width: 36,
          height: 48,
          borderRadius: 4,
          overflow: 'hidden',
          flexShrink: 0,
          background: 'var(--bg-deep)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {book.has_thumbnail ? (
          <LazyImg
            src={bookThumbUrl(book.id, book.cover_version)}
            alt=""
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        ) : (
          <CatIcon size={16} color="var(--text-muted)" />
        )}
      </div>

      <div className="book-row__main">
        <div className="book-row__title" style={{ fontSize: 16, fontWeight: 500 }}>
          <RecentlyAddedBadge addedAt={book.added_at} />
          {book.title}
        </div>
        <div
          className="book-row__meta"
          style={{
            fontSize: 13,
            color: 'var(--text-muted)',
            display: 'flex',
            flexWrap: 'wrap',
            gap: 6,
            marginTop: 4,
            alignItems: 'center',
          }}
        >
          {(book.page_count ?? 0) > 0 && (
            <span>{t('bookRow.pages', { count: book.page_count })}</span>
          )}
          {progress > 0 && (
            <span style={{ color: 'var(--gold-dim)' }}>
              <span aria-hidden="true">p. {lastPage}</span>
              <span className="sr-only">{t('a11y.lastReadPage', { page: lastPage })}</span>
            </span>
          )}
          {book.year && <span>{book.year}</span>}
          {book.publisher && <span>{book.publisher}</span>}
          {book.product_code && (
            <span title={t('bookDetails.productCode')}>{book.product_code}</span>
          )}
          {(book.genres || []).length > 0 && (
            <span style={{ color: 'var(--green, #5a9a5a)' }}>
              {(book.genres || []).slice(0, 3).join(', ')}
            </span>
          )}
          {book.is_explicit && (
            <span
              title={t('bookRow.explicitTitle')}
              style={{
                fontSize: 11,
                color: 'var(--danger)',
                background: 'rgba(180,60,60,0.12)',
                padding: '1px 6px',
                borderRadius: 8,
                border: '1px solid rgba(180,60,60,0.35)',
              }}
            >
              {t('bookRow.explicit')}
            </span>
          )}
          {book.is_missing ? (
            <span
              title={t('bookRow.missingTitle')}
              style={{
                fontSize: 11,
                color: 'var(--warning)',
                background: 'rgba(200,134,10,0.12)',
                padding: '1px 6px',
                borderRadius: 8,
                border: '1px solid rgba(200,134,10,0.4)',
              }}
            >
              {t('bookRow.missingFile')}
            </span>
          ) : (
            <>
              {book.indexed &&
                book.index_error !== 'image-only' &&
                book.index_error !== 'ocr' &&
                book.index_error !== 'ocr-failed' && (
                  <span
                    title={t('bookRow.indexedTitle')}
                    style={{
                      fontSize: 11,
                      color: 'var(--green)',
                      background: 'rgba(90,154,90,0.1)',
                      padding: '1px 6px',
                      borderRadius: 8,
                    }}
                  >
                    {t('bookRow.indexed')}
                  </span>
                )}
              {book.indexed && book.index_error === 'ocr' && !book.ocr_pages_skipped && (
                <span
                  title={t('bookRow.ocrIndexedTitle')}
                  style={{
                    fontSize: 11,
                    color: 'var(--green)',
                    background: 'rgba(90,154,90,0.1)',
                    padding: '1px 6px',
                    borderRadius: 8,
                    border: '1px solid rgba(90,154,90,0.35)',
                  }}
                >
                  {t('bookRow.ocrIndexed')}
                </span>
              )}
              {/* Indexed, but pages were abandoned (over the per-page OCR budget,
                  or the read failed), so some of the text may be missing. Amber
                  rather than green: the book is searchable but not fully read, and
                  a green badge here is what made that invisible (issue #450). */}
              {book.indexed && book.index_error === 'ocr' && (book.ocr_pages_skipped ?? 0) > 0 && (
                <span
                  title={t('bookRow.ocrPartialTitle', {
                    skipped: book.ocr_pages_skipped,
                    total: book.page_count || 0,
                  })}
                  style={{
                    fontSize: 11,
                    color: 'var(--warning)',
                    background: 'rgba(200,134,10,0.12)',
                    padding: '1px 6px',
                    borderRadius: 8,
                    border: '1px solid rgba(200,134,10,0.4)',
                  }}
                >
                  {t('bookRow.ocrPartial', {
                    read: Math.max((book.page_count || 0) - book.ocr_pages_skipped!, 0),
                    total: book.page_count || 0,
                  })}
                </span>
              )}
              {book.indexed && book.index_error === 'image-only' && (
                <span
                  title={t('bookRow.imageOnlyTitle')}
                  style={{
                    fontSize: 11,
                    color: 'var(--muted, #888)',
                    background: 'rgba(128,128,128,0.1)',
                    padding: '1px 6px',
                    borderRadius: 8,
                    border: '1px solid rgba(128,128,128,0.25)',
                  }}
                >
                  {t('bookRow.imageOnly')}
                </span>
              )}
              {/* OCR gave up after several runs in which no sampled page could be
                  read (the PDF can't be rendered). Red like a failed index, but
                  Re-OCR is still offered: it is how the book gets another try. */}
              {!book.index_failed && book.index_error === 'ocr-failed' && (
                <span
                  title={t('bookRow.ocrFailedTitle')}
                  style={{
                    fontSize: 11,
                    color: 'var(--danger)',
                    background: 'rgba(180,60,60,0.12)',
                    padding: '1px 6px',
                    borderRadius: 8,
                    border: '1px solid rgba(180,60,60,0.35)',
                  }}
                >
                  {t('bookRow.ocrFailed')}
                </span>
              )}
              {book.index_failed && (
                <span
                  title={
                    book.index_error
                      ? t('bookRow.indexFailedWithError', { error: book.index_error })
                      : t('bookRow.indexFailedTitle')
                  }
                  style={{
                    fontSize: 11,
                    color: 'var(--danger)',
                    background: 'rgba(180,60,60,0.12)',
                    padding: '1px 6px',
                    borderRadius: 8,
                    border: '1px solid rgba(180,60,60,0.35)',
                  }}
                >
                  {t('bookRow.indexFailed')}
                </span>
              )}
            </>
          )}
          <LinkedBookBadge book={book} />
          {(book.variant_count ?? 0) > 0 && (
            <span
              title={t('variants.otherVersions')}
              style={{
                fontSize: 11,
                padding: '1px 6px',
                borderRadius: 8,
                color: 'var(--variant)',
                background: 'rgba(79,209,197,0.12)',
                border: '1px solid rgba(79,209,197,0.35)',
              }}
            >
              {t('variants.badge', { count: book.variant_count! + 1 })}
            </span>
          )}
          {/* Tags link to the tags page (issue #517); LinkableTag is positioned,
              so it paints above the CardLink overlay instead of opening the book.
              Bulk mode keeps plain chips so a click still toggles selection. */}
          {(book.tags || []).map((tag) =>
            bulkMode ? (
              <span key={tag} style={rowTagStyle}>
                {displayLabel(tag)}
              </span>
            ) : (
              <LinkableTag key={tag} label={tag} style={rowTagStyle} />
            )
          )}
        </div>
      </div>

      <div
        className="book-row__end"
        style={{ display: 'flex', gap: 4, alignItems: 'center', flexShrink: 0 }}
      >
        {!bulkMode && listActions()}
        {!bulkMode && (
          <LuChevronRight
            className="book-row__chevron"
            size={16}
            color="var(--text-muted)"
            aria-hidden="true"
          />
        )}
      </div>
    </div>
  )
}
