import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import usePageTitle from '../../hooks/usePageTitle'
import useAsyncAction from '../../hooks/useAsyncAction'
import { LuArrowLeft, LuDownload, LuHeart } from 'react-icons/lu'
import api, { mediaUrl } from '../../api'
import type { Schema } from '../../api'
import { useFavorites } from '../../context/FavoritesContext'
import Spinner from '../Spinner'
import { PAGE_SPINNER_SIZE } from '../spinnerVariants'
import ShareLinkButton from '../share/ShareLinkButton'
import BookSystemCrumb from './BookSystemCrumb'
import MarkdownBookPage from './MarkdownBookPage'
import { isMarkdownBook } from '../../constants'

// A table or list without blank lines stays one page however long it is, and
// drawing Markdown takes seconds past this size, so such a page is shown as text.
export const MAX_MARKDOWN_CHARS = 100_000

const btnStyle = {
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  color: 'var(--text)',
  borderRadius: 4,
  padding: '4px 8px',
  display: 'flex',
  alignItems: 'center',
  cursor: 'pointer',
}

/**
 * Viewer for plain-text books — .txt, .md, .rtf (issue #200).
 *
 * These have no rendered pages, so instead of requesting page images we fetch
 * the backend's synthetic pages as text and render them in a readable column,
 * a .md file's as Markdown and the others' as written.
 * Pagination matches what the indexer wrote into the search index, so a search
 * result pointing at page 3 lands on the same page shown here.
 */
interface TextBookViewerProps {
  book: Schema<'BookDetail'>
  bookId: string
  backPath?: string | null
  /** The page on show; the reader keeps it, with the address and the last page read. */
  page: number
  onPageChange: (page: number) => void
}

export default function TextBookViewer({
  book,
  bookId,
  backPath,
  page,
  onPageChange,
}: TextBookViewerProps) {
  const { t } = useTranslation()
  usePageTitle(book.title)
  const navigate = useNavigate()
  const { isFavorite, toggleFavorite } = useFavorites()
  const { run: runFavorite, error: favoriteError } = useAsyncAction()
  const totalPages = book?.page_count || 1
  const [text, setText] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const contentRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    setText(null)
    setFailed(false)
    api
      .get(`/books/${bookId}/page/${page}/text`)
      .then((data) => {
        if (cancelled) return
        setText((data as Schema<'PageTextResponse'>).text || '')
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [bookId, page])

  // Start each page at the top; otherwise paging forward leaves the reader
  // halfway down the previous page's scroll position. Assigning scrollTop
  // rather than calling scrollTo() keeps this working in environments that do
  // not implement the method (jsdom, older browsers).
  useEffect(() => {
    if (contentRef.current) contentRef.current.scrollTop = 0
  }, [page])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as Element).matches('input, textarea')) return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'ArrowRight') onPageChange(Math.min(page + 1, totalPages))
      if (e.key === 'ArrowLeft') onPageChange(Math.max(page - 1, 1))
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [page, totalPages, onPageChange])

  const fav = isFavorite('book', bookId)

  return (
    <div
      className="fade-in"
      style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 12,
          padding: '10px 20px',
          background: 'var(--bg-panel)',
          borderBottom: '1px solid var(--border)',
          flexWrap: 'wrap',
        }}
      >
        <button
          onClick={() => void (backPath ? navigate(backPath) : navigate(-1))}
          aria-label={t('reader.back')}
          style={{
            background: 'none',
            color: 'var(--text-dim)',
            fontSize: 15,
            display: 'flex',
            alignItems: 'center',
            gap: 5,
            border: 'none',
            cursor: 'pointer',
          }}
        >
          <LuArrowLeft size={16} aria-hidden="true" /> {t('reader.back')}
        </button>
        <BookSystemCrumb system={book.game_system} />
        <h1
          style={{
            margin: 0,
            fontFamily: 'inherit',
            letterSpacing: 'normal',
            fontSize: 'inherit',
            color: 'inherit',
            fontWeight: 600,
            flex: 1,
            minWidth: 0,
          }}
        >
          {book.title}
        </h1>
        {totalPages > 1 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button
              onClick={() => onPageChange(Math.max(page - 1, 1))}
              disabled={page <= 1}
              aria-label={t('reader.previousPage')}
              style={{ ...btnStyle, opacity: page <= 1 ? 0.5 : 1 }}
            >
              ‹
            </button>
            <span style={{ color: 'var(--text-dim)', fontSize: 14 }}>
              {page} / {totalPages}
            </span>
            <button
              onClick={() => onPageChange(Math.min(page + 1, totalPages))}
              disabled={page >= totalPages}
              aria-label={t('reader.nextPage')}
              style={{ ...btnStyle, opacity: page >= totalPages ? 0.5 : 1 }}
            >
              ›
            </button>
          </div>
        )}
        {/* A failed toggle leaves the heart as it was and says why beside it. */}
        {favoriteError && (
          <span role="alert" style={{ color: 'var(--danger)', fontSize: 12 }}>
            {favoriteError}
          </span>
        )}
        <button
          onClick={() => void runFavorite(() => toggleFavorite('book', bookId))}
          aria-label={fav ? t('reader.removeFromFavorites') : t('reader.addToFavorites')}
          style={btnStyle}
        >
          <LuHeart size={16} fill={fav ? 'currentColor' : 'none'} aria-hidden="true" />
        </button>
        <ShareLinkButton resourceType="book" resourceId={bookId} title={book.title} compact />
        <a
          href={mediaUrl(`/books/${bookId}/file`)}
          download={book.filename || ''}
          aria-label={t('reader.downloadFile')}
          style={{ ...btnStyle, textDecoration: 'none' }}
        >
          <LuDownload size={16} aria-hidden="true" />
        </a>
      </div>

      <div ref={contentRef} style={{ flex: 1, overflow: 'auto', padding: '32px 20px' }}>
        {text === null && !failed ? (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <Spinner size={PAGE_SPINNER_SIZE} />
          </div>
        ) : text !== null && isMarkdownBook(book) && text.length <= MAX_MARKDOWN_CHARS ? (
          <MarkdownBookPage text={text} page={page} />
        ) : (
          <pre
            data-selectable
            style={{
              maxWidth: 760,
              margin: '0 auto',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
              fontFamily: 'var(--font-body, system-ui), sans-serif',
              fontSize: 16,
              lineHeight: 1.7,
              color: 'var(--text)',
            }}
          >
            {failed ? t('reader.textUnavailable') : text}
          </pre>
        )}
      </div>
    </div>
  )
}
