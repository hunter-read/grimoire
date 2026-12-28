import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import usePageTitle from '../../hooks/usePageTitle'
import useAsyncAction from '../../hooks/useAsyncAction'
import useIsMobile from '../../hooks/useIsMobile'
import { LuArrowLeft, LuDownload, LuHeart, LuList } from 'react-icons/lu'
import api, { mediaUrl } from '../../api'
import type { Schema } from '../../api'
import { useFavorites } from '../../context/FavoritesContext'
import Spinner from '../Spinner'
import { PAGE_SPINNER_SIZE } from '../spinnerVariants'
import ShareLinkButton from '../share/ShareLinkButton'
import BookSystemCrumb from './BookSystemCrumb'
import MarkdownBookPage from './MarkdownBookPage'
import TocSidebar from './TocSidebar'
import type { TocNode } from './TocEntry'
import findHeading from './findHeading'
import { isMarkdownBook } from '../../constants'

// A table or list without blank lines stays one page however long it is, and
// drawing Markdown takes seconds past this size, so such a page is shown as text.
export const MAX_MARKDOWN_CHARS = 100_000

const NO_TOC: TocNode[] = []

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
 *
 * A .md file's headings are its table of contents, in a sidebar and wherever the
 * file has a `[TOC]` line.
 */
interface TextBookViewerProps {
  book: Schema<'BookDetail'>
  bookId: string
  backPath?: string | null
  /** The page on show; the reader keeps it, with the address and the last page read. */
  page: number
  onPageChange: (page: number) => void
  /** Goes to a page picked from the contents, which Back returns from. */
  onJumpToPage: (page: number) => void
}

export default function TextBookViewer({
  book,
  bookId,
  backPath,
  page,
  onPageChange,
  onJumpToPage,
}: TextBookViewerProps) {
  const { t } = useTranslation()
  usePageTitle(book.title)
  const navigate = useNavigate()
  const { isFavorite, toggleFavorite } = useFavorites()
  const { run: runFavorite, error: favoriteError } = useAsyncAction()
  const totalPages = book?.page_count || 1
  const isMarkdown = isMarkdownBook(book)
  const isMobilePhone = useIsMobile(640)
  // Kept with its page, so that the last page's text is never taken for this one's.
  const [loaded, setLoaded] = useState<{ page: number; text: string } | null>(null)
  const text = loaded?.page === page ? loaded.text : null
  const [failed, setFailed] = useState(false)
  const [toc, setToc] = useState(NO_TOC)
  const [tocOpen, setTocOpen] = useState(false)
  // The heading picked from the contents, until its page is there to scroll.
  const [target, setTarget] = useState<TocNode | null>(null)
  const contentRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!isMarkdown) return
    let cancelled = false
    api
      .get(`/books/${bookId}/toc`)
      .then((data) => {
        if (!cancelled) setToc((data as Schema<'TocResponse'>).toc)
      })
      // Without its contents the book still reads fine.
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [bookId, isMarkdown])

  useEffect(() => {
    let cancelled = false
    setLoaded(null)
    setFailed(false)
    api
      .get(`/books/${bookId}/page/${page}/text`)
      .then((data) => {
        if (cancelled) return
        setLoaded({ page, text: (data as Schema<'PageTextResponse'>).text || '' })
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

  const selectHeading = useCallback(
    (node: TocNode) => {
      setTarget(node)
      // On a phone the contents cover the page.
      if (isMobilePhone) setTocOpen(false)
      if (node.page !== page) onJumpToPage(node.page)
    },
    [isMobilePhone, page, onJumpToPage]
  )

  useEffect(() => {
    if (!target) return
    // Turned to another page before this one arrived.
    if (target.page !== page) return setTarget(null)
    if (text === null) return
    if (contentRef.current) findHeading(contentRef.current, target)?.scrollIntoView()
    setTarget(null)
  }, [target, page, text])

  const hasToc = toc.length > 0
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as Element).matches('input, textarea')) return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'ArrowRight') onPageChange(Math.min(page + 1, totalPages))
      if (e.key === 'ArrowLeft') onPageChange(Math.max(page - 1, 1))
      if (e.key === 't' && hasToc) setTocOpen((open) => !open)
      if (e.key === 'Escape') setTocOpen(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [page, totalPages, onPageChange, hasToc])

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
            // Wide enough that a phone wraps the buttons, not the title's letters.
            flex: '1 1 160px',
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
        {hasToc && (
          <button
            onClick={() => setTocOpen((open) => !open)}
            aria-label={t('reader.contents')}
            aria-expanded={tocOpen}
            style={{ ...btnStyle, color: tocOpen ? 'var(--gold)' : btnStyle.color }}
          >
            <LuList size={16} aria-hidden="true" />
          </button>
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

      <div style={{ display: 'flex', flex: 1, minHeight: 0, position: 'relative' }}>
        <div
          ref={contentRef}
          // Behind the contents on a phone; kept there so its place is not lost.
          inert={tocOpen && isMobilePhone}
          style={{ flex: 1, minWidth: 0, overflow: 'auto', padding: '32px 20px' }}
        >
          {text === null && !failed ? (
            <div style={{ textAlign: 'center', padding: 40 }}>
              <Spinner size={PAGE_SPINNER_SIZE} />
            </div>
          ) : text !== null && isMarkdown && text.length <= MAX_MARKDOWN_CHARS ? (
            <MarkdownBookPage text={text} page={page} toc={toc} onSelectHeading={selectHeading} />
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
        {tocOpen && (
          <div
            style={isMobilePhone ? { position: 'absolute', inset: 0, display: 'flex' } : undefined}
          >
            <TocSidebar
              bookId={bookId}
              entries={toc}
              currentPage={page}
              onGoToPage={(_, node) => selectHeading(node)}
              onClose={() => setTocOpen(false)}
            />
          </div>
        )}
      </div>
    </div>
  )
}
