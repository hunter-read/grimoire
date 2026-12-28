import { useState, useEffect, useCallback, useRef, lazy, Suspense } from 'react'
import {
  useParams,
  useNavigate,
  useSearchParams,
  useLocation,
  useNavigationType,
} from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft, LuDownload } from 'react-icons/lu'
import api, { bookPageUrl, mediaUrl } from '../api'
import type { ApiError, Schema } from '../api'
import {
  isArchiveBook,
  isComicBook,
  isDocumentBook,
  isSingleImageBook,
  isTextBook,
} from '../constants'
import PageLoader from '../components/PageLoader'
import { getBookPrefs, saveBookPrefs, saveRecentBook } from '../hooks/useBookPrefs'
import { getUserPrefs, getWheelAction } from '../hooks/useUserPrefs'
import { useFavorites } from '../context/FavoritesContext'
import useReaderGestures from '../hooks/useReaderGestures'
import useReaderZoom, { panForTurn, renderWidthFor } from '../hooks/useReaderZoom'
import useIsMobile from '../hooks/useIsMobile'
import usePageTitle from '../hooks/usePageTitle'
import useAsyncAction from '../hooks/useAsyncAction'
import TocSidebar from '../components/reader/TocSidebar'
import SearchSidebar from '../components/reader/SearchSidebar'
import BookmarkSidebar from '../components/reader/BookmarkSidebar'
import DetailsSidebar from '../components/reader/DetailsSidebar'
import BookmarkDialog from '../components/reader/BookmarkDialog'
import type { PendingBookmark } from '../components/reader/BookmarkDialog'
import SelectionPopup from '../components/reader/SelectionPopup'
import type { TextSelection } from '../components/reader/SelectionPopup'
import ReaderToolbar from '../components/reader/ReaderToolbar'
import SpreadPage from '../components/reader/SpreadPage'
import SinglePage from '../components/reader/SinglePage'
import PageTextForScreenReaders from '../components/reader/PageTextForScreenReaders'
import ZoomTiles from '../components/reader/ZoomTiles'
import ImageBookViewer from '../components/reader/ImageBookViewer'
import TextBookViewer from '../components/reader/TextBookViewer'
import CutoutStage from '../components/reader/export/CutoutStage'
import ExportSidebar from '../components/reader/export/ExportSidebar'
import usePageExport from '../components/reader/export/usePageExport'
import useKeepAwake from '../hooks/useKeepAwake'
import { browserEmbedsPdf } from '../utils/pdfEmbed'
import {
  PAGE_WIDTH,
  PRELOAD_CACHE_MAX,
  SPREAD_WIDTH,
  TEXT_CACHE_MAX,
  pruneCache,
} from '../components/reader/pageRender'

type Book = Schema<'BookDetail'>
type ReaderMode = 'page' | 'spread' | 'pdf'
type Panel = 'toc' | 'search' | 'bookmarks' | 'export' | 'details'
type Axis = 'x' | 'y'

// pdf.js is heavy, and only phones and tablets in PDF mode need it here.
const PdfDocumentViewer = lazy(() => import('../components/reader/PdfDocumentViewer'))

const READER_MODE_LIST: readonly ReaderMode[] = ['page', 'spread', 'pdf']
const READER_MODES: readonly unknown[] = READER_MODE_LIST
const isReaderMode = (value: unknown): value is ReaderMode => READER_MODES.includes(value)

const pageInAddress = (params: URLSearchParams) => parseInt(params.get('page') ?? '') || 1

export default function ReaderView() {
  const { t } = useTranslation()
  // A book left open at the table shouldn't lock the screen (issue #1092).
  useKeepAwake()
  const { bookId = '' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const navigationType = useNavigationType()
  const [searchParams, setSearchParams] = useSearchParams()
  // Capture the referring path on mount so the back button always exits the reader in one click,
  // regardless of how many jump-navigation history entries were pushed (ToC, bookmarks, search).
  const backPathRef = useRef(location.state?.from ?? null)

  // Exiting the reader is a *return* to the referring view, not a fresh visit, so
  // flag it: views that persist transient state (in-system search, sort/filter)
  // restore it only when this flag is present. Falling back to history.back()
  // preserves that state implicitly, since the entry is still on the stack.
  // The in-app PDF viewer's annotations live only in the page until saved as
  // a copy, so leaving the viewer with some unsaved asks first.
  const pdfDirtyRef = useRef(false)
  const confirmLeavePdf = () =>
    !pdfDirtyRef.current || window.confirm(t('reader.pdfViewer.discardConfirm'))
  const goBack = () => {
    if (!confirmLeavePdf()) return
    pdfDirtyRef.current = false
    if (backPathRef.current) void navigate(backPathRef.current, { state: { restoreView: true } })
    // Past the pages jumped to as well, each of which is an entry of its own.
    else void navigate(-1 - (location.state?.readerJumps ?? 0))
  }

  const _prefs = getBookPrefs(bookId)
  const _userPrefs = getUserPrefs()
  const initialPage: number = parseInt(searchParams.get('page') ?? '') || _prefs.page || 1
  const isMobilePhone = useIsMobile(640)
  const _globalMode = isReaderMode(_userPrefs.readerMode) ? _userPrefs.readerMode : null
  const viewParam = searchParams.get('view')
  const preferredMode: ReaderMode = isReaderMode(viewParam)
    ? viewParam
    : (_globalMode ?? (isReaderMode(_prefs.mode) ? _prefs.mode : 'page'))
  // A phone is too narrow for a two-page spread.
  const initialMode: ReaderMode =
    isMobilePhone && preferredMode === 'spread' ? 'page' : preferredMode
  // Where the browser can't show a PDF itself (phones, tablets), PDF mode is
  // the in-app pdf.js viewer instead of a frame (issue #890).
  const [embedsPdf] = useState(browserEmbedsPdf)

  const initialSpreadOffset = _prefs.spreadOffset ?? 0
  // Per book: one full of two-page art can stay joined while others don't (issue #588).
  const initialJoinSpread = _prefs.joinSpread === true

  const [book, setBook] = useState<Book | null>(null)
  // Why the book could not be opened, shown in place of the reader.
  const [loadError, setLoadError] = useState<string | null>(null)
  const [currentPage, setCurrentPage] = useState(initialPage)
  const [totalPages, setTotalPages] = useState(0)
  const [mode, setMode] = useState(initialMode)
  const [spreadOffset, setSpreadOffset] = useState(initialSpreadOffset)
  const [joinSpread, setJoinSpread] = useState(initialJoinSpread)
  const [pageInput, setPageInput] = useState(String(initialPage))
  const [panel, setPanel] = useState<Panel | null>(null)
  const [editingDetails, setEditingDetails] = useState(false)
  const [activeSearchQuery, setActiveSearchQuery] = useState<string | null>(null)
  const [activeHighlight, setActiveHighlight] = useState<string | null>(null)
  const [bookmarkRefreshKey, setBookmarkRefreshKey] = useState(0)
  const [selectionPopup, setSelectionPopup] = useState<TextSelection | null>(null)
  const [pendingBookmark, setPendingBookmark] = useState<PendingBookmark | null>(null)
  const [pendingLabel, setPendingLabel] = useState('')
  const [pendingNotes, setPendingNotes] = useState('')
  const {
    run: runBookmarkSave,
    busy: bookmarkSaving,
    error: bookmarkError,
    setError: setBookmarkError,
  } = useAsyncAction()
  const [showShortcuts, setShowShortcuts] = useState(false)

  const { isFavorite, toggleFavorite } = useFavorites()
  // The toolbar's favorite: a failed toggle leaves the heart as it was and
  // says why under the toolbar.
  const { run: runFavorite, error: favoriteError } = useAsyncAction()
  // Said aloud for a shortcut that changes something with no visible focus
  // change to show for it (the favorite heart).
  const [announcement, setAnnouncement] = useState('')

  const directionRef = useRef(1)
  const axisRef = useRef<Axis>('x')
  // The page on screen, for handlers that outlive a render (the selection
  // listener). Starts at the page the book opened on, and follows every change
  // - goToPage's, and the clamp when a saved page is past the end.
  const currentPageRef = useRef(initialPage)
  useEffect(() => {
    currentPageRef.current = currentPage
  }, [currentPage])
  const contentRef = useRef<HTMLDivElement>(null)
  // Set below once zoom state exists; goToPage calls it to carry zoom over.
  const turnPanRef = useRef<((direction: number) => void) | null>(null)
  // When true, the next setSearchParams call will push a new history entry
  // rather than replacing the current one. Set before any jump navigation
  // (ToC, bookmarks) so the back button returns to the page before the jump.
  const pushNextRef = useRef(false)
  const preloadCacheRef = useRef<Record<string, HTMLImageElement>>({})
  const pageTextCacheRef = useRef<Record<number, string>>({})
  const wordsCacheRef = useRef<Record<number, Schema<'PageWordsResponse'> | null>>({})
  const [, setPageTextVersion] = useState(0)
  const [, setWordsVersion] = useState(0)

  useEffect(() => {
    // The view remounts per book (see BookReader), so a load still in flight
    // when it goes belongs to a book nobody is reading any more: it must not
    // mark that book as the most recent one.
    let cancelled = false
    ;(api.get(`/books/${bookId}`) as Promise<Book>)
      .then((b) => {
        if (cancelled) return
        const pageCount = b.page_count ?? 0
        setBook(b)
        setTotalPages(pageCount)
        // The saved page can be past the end when the file was replaced by a
        // shorter one (issue #497) - open on its last page instead of a blank one.
        if (pageCount > 0) {
          setCurrentPage((p) => Math.min(p, pageCount))
          setPageInput((v) => (parseInt(v) > pageCount ? String(pageCount) : v))
        }
        saveRecentBook(b)
      })
      .catch((e: unknown) => {
        if (cancelled) return
        setLoadError(
          (e as ApiError | undefined)?.status === 404
            ? t('reader.notFound')
            : t('reader.loadFailed')
        )
      })
    return () => {
      cancelled = true
    }
  }, [bookId, t])

  const goToPage = useCallback(
    (p: number, currentMode?: ReaderMode, axis: Axis = 'x') => {
      if (totalPages === 0) return
      let page = Math.max(1, Math.min(p, totalPages))
      if ((currentMode ?? mode) === 'spread') {
        // Snap to the nearest left page based on spreadOffset.
        // offset=0: left pages are even (2,4,6…), page 1 stands alone.
        // offset=1: left pages are odd (1,3,5…), cover is part of a spread.
        const isLeftPage = spreadOffset === 1 ? page % 2 !== 0 : page % 2 === 0 || page === 1
        if (!isLeftPage) page = page - 1
      }
      directionRef.current = page >= currentPageRef.current ? 1 : -1
      axisRef.current = axis
      if (page !== currentPageRef.current) turnPanRef.current?.(directionRef.current)
      currentPageRef.current = page
      setCurrentPage(page)
      setPageInput(String(page))
    },
    [totalPages, mode, spreadOffset]
  )

  // Zoom/pan for the page image. Reset for a new book or view mode, but kept
  // across page turns: reading a small-print book zoomed in shouldn't mean
  // zooming in again on every page. See turnPanRef below for where it lands.
  const {
    zoom,
    pan,
    setPan,
    setZoomDirect,
    zoomRef,
    panRef,
    zoomIn,
    zoomOut,
    resetZoom,
    zoomAt,
    canZoomIn,
    canZoomOut,
    isZoomed,
  } = useReaderZoom({ resetKey: `${bookId}:${mode}` })

  // A page turned while zoomed keeps the zoom and the column you were reading,
  // and arrives at the top of the next page (the bottom when going back), as a
  // continuous scroll would. Measured from the page being left.
  useEffect(() => {
    turnPanRef.current = (direction: number) => {
      const view = contentRef.current
      if (zoomRef.current <= 1 || !view) return
      const pages = [...view.querySelectorAll<HTMLImageElement>('img[data-page-image]')]
      if (!pages.length) return
      const v = view.getBoundingClientRect()
      const centre = v.top + v.height / 2
      const rects = pages.map((el) => el.getBoundingClientRect())
      setPan(
        panForTurn({
          direction,
          zoom: zoomRef.current,
          pan: panRef.current,
          top: Math.min(...rects.map((r) => r.top)) - centre,
          bottom: Math.max(...rects.map((r) => r.bottom)) - centre,
          viewHeight: v.height,
        })
      )
    }
  })

  useEffect(() => {
    setSelectionPopup(null)
    saveBookPrefs(bookId, { page: currentPage })
  }, [currentPage, bookId])

  // Export (issue #207). The pages on screen are what "This page" / "This
  // spread" mean and what the cut-out stage draws on. Comic archives page in
  // the reader but are not documents the server can export from.
  const spreadShown =
    mode === 'spread' && (spreadOffset === 1 || currentPage !== 1) && currentPage + 1 <= totalPages
  const exportPages = spreadShown ? [currentPage, currentPage + 1] : [currentPage]
  const exporter = usePageExport({
    basePath: `/books/${bookId}`,
    title: book?.title || '',
    visiblePages: exportPages,
    active: panel === 'export',
  })
  const canExport = !!book && !isComicBook(book)
  const openExport = () => {
    // The PDF viewers have no page to draw on or count from.
    if (mode === 'pdf') {
      if (!confirmLeavePdf()) return
      pdfDirtyRef.current = false
      setMode('page')
    }
    exporter.openAt(exportPages)
    setPanel('export')
  }
  // Read through a ref by the keyboard handler, which would otherwise have to
  // re-subscribe on every render to see the current pages.
  const openExportRef = useRef(openExport)
  openExportRef.current = openExport
  const showStage = panel === 'export' && exporter.tab === 'cut'

  const togglePanel = (name: Panel) => setPanel((p) => (p === name ? null : name))

  useEffect(() => {
    if (!book || mode === 'pdf' || isTextBook(book)) return
    const pages = [currentPage]
    if (
      mode === 'spread' &&
      (spreadOffset === 1 || currentPage !== 1) &&
      currentPage + 1 <= totalPages
    )
      pages.push(currentPage + 1)
    pages.forEach((p) => {
      if (pageTextCacheRef.current[p] !== undefined) return
      api
        .get(`/books/${bookId}/page/${p}/text`)
        .then((data) => {
          pageTextCacheRef.current[p] = (data as Schema<'PageTextResponse'>).text || ''
          pruneCache(pageTextCacheRef, TEXT_CACHE_MAX)
          setPageTextVersion((v) => v + 1)
        })
        .catch(() => {
          pageTextCacheRef.current[p] = ''
          pruneCache(pageTextCacheRef, TEXT_CACHE_MAX)
        })
    })
  }, [currentPage, mode, spreadOffset, book, bookId, totalPages])

  useEffect(() => {
    if (!isDocumentBook(book) || mode === 'pdf') return
    const pages = [currentPage]
    if (
      mode === 'spread' &&
      (spreadOffset === 1 || currentPage !== 1) &&
      currentPage + 1 <= totalPages
    )
      pages.push(currentPage + 1)
    pages.forEach((p) => {
      if (wordsCacheRef.current[p] !== undefined) return
      wordsCacheRef.current[p] = null
      api
        .get(`/books/${bookId}/page/${p}/words`)
        .then((data) => {
          wordsCacheRef.current[p] = data as Schema<'PageWordsResponse'>
          pruneCache(wordsCacheRef, TEXT_CACHE_MAX)
          setWordsVersion((v) => v + 1)
        })
        .catch(() => {
          wordsCacheRef.current[p] = null
          pruneCache(wordsCacheRef, TEXT_CACHE_MAX)
        })
    })
  }, [currentPage, mode, spreadOffset, book, bookId, totalPages])

  useEffect(() => {
    const onMouseUp = (e: MouseEvent) => {
      const target = e.target as Element
      if (target.closest('[data-bookmark-ui]')) return
      setTimeout(() => {
        const sel = window.getSelection()
        if (!sel || sel.isCollapsed || !sel.toString().trim()) {
          if (!target.closest('[data-bookmark-ui]')) setSelectionPopup(null)
          return
        }
        if (!sel.anchorNode?.parentElement?.closest('[data-selectable]')) {
          setSelectionPopup(null)
          return
        }
        const rect = sel.getRangeAt(0).getBoundingClientRect()
        setSelectionPopup({
          x: rect.left + rect.width / 2,
          y: rect.top,
          text: sel.toString().trim(),
          page: currentPageRef.current,
        })
      }, 0)
    }
    document.addEventListener('mouseup', onMouseUp)
    return () => document.removeEventListener('mouseup', onMouseUp)
  }, [])

  // A failed save keeps the dialog open, with what was typed, and says why.
  const saveBookmark = () => {
    if (!pendingBookmark) return
    void runBookmarkSave(async () => {
      await api.post('/bookmarks', {
        book_id: bookId,
        page_number: pendingBookmark.page,
        label: pendingLabel.trim(),
        notes: pendingNotes.trim(),
        selected_text: pendingBookmark.selectedText || null,
      })
      setBookmarkRefreshKey((k) => k + 1)
      setPendingBookmark(null)
      setPendingLabel('')
      setPendingNotes('')
      window.getSelection()?.removeAllRanges()
      setSelectionPopup(null)
    })
  }

  // Page URLs carry the book's content token so that replacing the PDF on disk
  // busts the browser's (year-long, immutable) cache of the previous renders.
  const contentToken = book?.content_token
  const pageUrl = useCallback(
    (p: number, width: number) => bookPageUrl(bookId, p, width, contentToken),
    [bookId, contentToken]
  )

  useEffect(() => {
    if (!book || mode === 'pdf' || isTextBook(book)) return
    const w = mode === 'spread' ? SPREAD_WIDTH : PAGE_WIDTH
    const forward = directionRef.current >= 0
    const ahead = mode === 'spread' ? 12 : 6
    const behind = mode === 'spread' ? 4 : 2
    const start = currentPage - (forward ? behind : ahead)
    const end = currentPage + (forward ? ahead : behind)
    const visible = new Set(mode === 'spread' ? [currentPage, currentPage + 1] : [currentPage])
    for (let p = start; p <= end; p++) {
      if (p < 1 || p > totalPages || visible.has(p)) continue
      const key = `${p}:${w}`
      if (!preloadCacheRef.current[key]) {
        const img = new Image()
        img.src = bookPageUrl(bookId, p, w, contentToken)
        preloadCacheRef.current[key] = img
      }
    }
    // Drop the oldest decoded bitmaps so a long flip-through doesn't pin every
    // page it passed in memory (each is ~12MB decoded, WebP size notwithstanding).
    pruneCache(preloadCacheRef, PRELOAD_CACHE_MAX)
  }, [currentPage, mode, book, bookId, totalPages, contentToken])

  // For the contents, bookmarks and search hits: the browser's Back button
  // returns to the page left. A jump to the page on screen is no entry of its own.
  const jumpToPage = useCallback(
    (page: number, currentMode?: ReaderMode) => {
      const from = currentPageRef.current
      goToPage(page, currentMode)
      pushNextRef.current = currentPageRef.current !== from
    },
    [goToPage]
  )

  // The browser's Back and Forward go to the page of the entry they land on. The
  // view mode stays as it is, and the address follows it below.
  const handledEntryRef = useRef(location.key)
  // The state of an entry just written, until the router renders it: a page
  // turned right after a jump would otherwise lose the jump from the count.
  const writtenStateRef = useRef<{ readerJumps?: number } | null>(null)
  useEffect(() => {
    if (handledEntryRef.current === location.key) return
    handledEntryRef.current = location.key
    writtenStateRef.current = null
    if (navigationType !== 'POP') return
    const page = pageInAddress(searchParams)
    if (totalPages > 0) {
      goToPage(page, isTextBook(book) ? 'page' : undefined)
      return
    }
    // Still loading: the book clamps the page once its length is known.
    currentPageRef.current = page
    setCurrentPage(page)
    setPageInput(String(page))
  }, [location.key]) // eslint-disable-line react-hooks/exhaustive-deps

  // The address says which page is open from the start, as a book resumed where
  // it was left opens without one, and Back would not know where to return.
  useEffect(() => {
    // The ref, as the effect above may just have moved on from `currentPage`.
    const page = currentPageRef.current
    const push = pushNextRef.current
    pushNextRef.current = false
    const shown = pageInAddress(searchParams) === page
    if (shown && (searchParams.get('view') ?? 'page') === mode) return
    const params: Record<string, string> = {}
    if (page > 1) params.page = String(page)
    if (mode !== 'page') params.view = mode
    const current = writtenStateRef.current ?? location.state
    const jumps = (current?.readerJumps ?? 0) + (push ? 1 : 0)
    const state = jumps ? { ...current, readerJumps: jumps } : current
    writtenStateRef.current = state
    setSearchParams(params, { replace: !push, ...(state && { state }) })
  }, [currentPage, mode, location.key]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (mode === 'spread') goToPage(currentPage, 'spread')
  }, [mode]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (mode === 'spread') goToPage(currentPage, 'spread')
  }, [spreadOffset]) // eslint-disable-line react-hooks/exhaustive-deps

  // Neither viewer shows anything but a PDF: a frame would only download the
  // file. Any other book in PDF mode falls back to page view.
  const pdfModeAvailable = !book || book.mime_type === 'application/pdf'
  const pdfInApp = mode === 'pdf' && !embedsPdf && pdfModeAvailable
  // Until the effect below moves such a book on to page view, it renders as one.
  const pdfInFrame = mode === 'pdf' && embedsPdf && pdfModeAvailable
  useEffect(() => {
    if (mode === 'pdf' && !pdfModeAvailable) setMode('page')
  }, [mode, pdfModeAvailable])
  const availableModes = READER_MODE_LIST.filter(
    (m) => !(m === 'spread' && isMobilePhone) && !(m === 'pdf' && !pdfModeAvailable)
  )
  // The in-app viewer saying which page has scrolled into view. Not goToPage:
  // that would also slide the page image along as if it were turned.
  const followPdfPage = useCallback((page: number) => {
    currentPageRef.current = page
    setCurrentPage(page)
    setPageInput(String(page))
  }, [])

  // A text document always turns one page at a time, whatever the view mode.
  const goToTextPage = useCallback((page: number) => goToPage(page, 'page'), [goToPage])
  const jumpToTextPage = useCallback((page: number) => jumpToPage(page, 'page'), [jumpToPage])
  const readsAsText = isTextBook(book)

  const step = mode === 'spread' ? 2 : 1
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      if (el?.tagName === 'INPUT' || el?.tagName === 'TEXTAREA' || el?.isContentEditable) return
      // A modified key belongs to the browser or a screen reader: Cmd/Ctrl+F
      // is find (and used to favorite the book too), Alt+Left is back.
      if (e.ctrlKey || e.metaKey || e.altKey) return
      // TextBookViewer turns its own pages, and has nothing to zoom.
      if (mode !== 'pdf' && !readsAsText) {
        if (e.key === 'ArrowLeft') {
          e.preventDefault()
          goToPage(currentPage - step, undefined, 'x')
        }
        if (e.key === 'ArrowRight') {
          e.preventDefault()
          goToPage(currentPage + step, undefined, 'x')
        }
        if (e.key === 'ArrowUp') {
          e.preventDefault()
          goToPage(currentPage - step, undefined, 'y')
        }
        if (e.key === 'ArrowDown') {
          e.preventDefault()
          goToPage(currentPage + step, undefined, 'y')
        }
      }
      // Zoom shortcuts. Deliberately non-letter keys — the reader already binds
      // bare f/t/b/s. The native PDF viewer has its own zoom, so skip them there.
      if (mode !== 'pdf' && !readsAsText) {
        if (e.key === '+' || e.key === '=') {
          e.preventDefault()
          zoomIn()
        }
        if (e.key === '-' || e.key === '_') {
          e.preventDefault()
          zoomOut()
        }
        if (e.key === '0') {
          e.preventDefault()
          resetZoom()
        }
      }
      if (e.key === 'f') {
        const wasFavorite = isFavorite('book', bookId)
        toggleFavorite('book', bookId).catch(() => setAnnouncement(t('common.error')))
        setAnnouncement(t(wasFavorite ? 'a11y.favoriteOff' : 'a11y.favoriteOn'))
      }
      if (e.key === 't' && isDocumentBook(book)) togglePanel('toc')
      if (e.key === 'b') togglePanel('bookmarks')
      if (e.key === 's') togglePanel('search')
      if (e.key === 'e' && canExport) {
        if (panel === 'export') setPanel(null)
        else openExportRef.current()
      }
      if (e.key === '?') setShowShortcuts((v) => !v)
      // The shortcut list lies over a panel, so it goes first. A dialog over the
      // page, or a list box being closed, has its own use for the key, and a form
      // half filled in is only left by its own buttons.
      if (e.key === 'Escape' && !e.defaultPrevented) {
        if (showShortcuts) setShowShortcuts(false)
        else if (panel && !pendingBookmark && !editingDetails && el?.tagName !== 'SELECT') {
          if (panel === 'search') setActiveSearchQuery(null)
          setPanel(null)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [
    mode,
    currentPage,
    step,
    goToPage,
    bookId,
    isFavorite,
    toggleFavorite,
    t,
    zoomIn,
    zoomOut,
    resetZoom,
    panel,
    canExport,
    book,
    readsAsText,
    showShortcuts,
    pendingBookmark,
    editingDetails,
  ])

  // Page images are pre-rendered WebP, so scaling them up in CSS softens the
  // text. Past the threshold, re-request the page at a higher render width and
  // let the browser swap it in — the CSS transform covers the intervening
  // frames, so zooming stays smooth while the sharper image loads.
  const baseWidth = mode === 'spread' ? SPREAD_WIDTH : PAGE_WIDTH
  const renderWidth = renderWidthFor(baseWidth, zoom)

  // Past what that whole-page image can show, sharp tiles of the visible area
  // go over it (issue #574). Pages without geometry (comics) keep the image.
  const renderTiles = (
    p: number,
    wd: Schema<'PageWordsResponse'> | null | undefined,
    { joined = false } = {}
  ) =>
    wd && wd.width > 0 ? (
      <ZoomTiles
        rounded={!joined}
        bookId={bookId}
        page={p}
        contentToken={contentToken}
        aspect={wd.height / wd.width}
        zoom={zoom}
        pan={pan}
        imageWidth={renderWidth}
        viewRef={contentRef}
      />
    ) : null

  const wheelAction = getWheelAction()

  const { handleTouchStart, handleTouchMove, handleTouchEnd, handleMouseDown } = useReaderGestures({
    mode,
    currentPage,
    zoom,
    pan,
    zoomRef,
    panRef,
    setPan,
    setZoomDirect,
    zoomAt,
    // The hook only ever passes `undefined` for the mode, so the narrower ReaderMode holds.
    goToPage: goToPage as Parameters<typeof useReaderGestures>[0]['goToPage'],
    contentRef,
    wheelAction,
  })

  usePageTitle(book?.title ?? null)

  const backButton = (
    <button
      onClick={goBack}
      aria-label={t('common.back')}
      style={{
        background: 'none',
        border: 'none',
        color: 'var(--text-muted)',
        cursor: 'pointer',
        display: 'inline-flex',
        alignItems: 'center',
        gap: 6,
        marginBottom: 24,
      }}
    >
      <LuArrowLeft size={16} aria-hidden="true" /> {t('common.back')}
    </button>
  )

  if (loadError)
    return (
      <div style={{ padding: 40, textAlign: 'center' }}>
        {backButton}
        <p role="alert" style={{ color: 'var(--text-muted)' }}>
          {loadError}
        </p>
      </div>
    )

  if (!book) return <PageLoader />

  if (isSingleImageBook(book)) {
    return <ImageBookViewer book={book} bookId={bookId} backPath={backPathRef.current} />
  }

  // Text documents have no rendered pages — they read as formatted text
  // instead of page images (issue #200).
  if (isTextBook(book)) {
    return (
      <TextBookViewer
        book={book}
        bookId={bookId}
        onBack={goBack}
        page={currentPage}
        onPageChange={goToTextPage}
        onJumpToPage={jumpToTextPage}
      />
    )
  }

  // Archives have no page reader — offer a download instead of a broken viewer.
  if (isArchiveBook(book)) {
    return (
      <div style={{ padding: 40, textAlign: 'center' }}>
        {backButton}
        <h2 style={{ marginBottom: 8 }}>{book.title}</h2>
        <p style={{ color: 'var(--text-muted)', marginBottom: 24 }}>
          {t('reader.archiveNotViewable')}
        </p>
        <a
          href={mediaUrl(`/books/${bookId}/file`)}
          download={book.filename || ''}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 8,
            padding: '10px 18px',
            borderRadius: 8,
            background: 'var(--gold)',
            color: 'var(--bg-deep)',
            fontWeight: 500,
            textDecoration: 'none',
          }}
        >
          <LuDownload size={16} aria-hidden="true" /> {t('common.download')}
        </a>
      </div>
    )
  }

  const rightPage = currentPage + 1
  // With offset=0: page 1 stands alone; with offset=1, page 1 pairs with page 2.
  const hasRight =
    mode === 'spread' && (spreadOffset === 1 || currentPage !== 1) && rightPage <= totalPages

  // Short on purpose: the page's text used to be the alt, which a screen
  // reader reads as one unbroken block. It now has its own paragraphs
  // (PageTextForScreenReaders).
  const getAlt = (p: number) => `${t('reader.page')} ${p} — ${book.title}`
  const pagesShown = hasRight ? [currentPage, rightPage] : [currentPage]
  const pageStatus = hasRight
    ? t('a11y.pagesOf', { first: currentPage, last: rightPage, total: totalPages })
    : t('a11y.readingProgress', { page: currentPage, total: totalPages })

  // `flex: 1` rather than `height: 100%`: `main` is a flex column that may also
  // hold the pending-invites banner, and a 100%-tall reader under it overflows
  // the bottom, hiding the foot of the page behind the mobile nav (issue #520).
  return (
    <div
      className="fade-in"
      style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}
    >
      <ReaderToolbar
        book={book}
        bookId={bookId}
        mode={mode}
        modes={availableModes}
        pdfInApp={pdfInApp}
        onModeChange={(key) => {
          if (key === mode || !confirmLeavePdf()) return
          pdfDirtyRef.current = false
          setMode(key)
          saveBookPrefs(bookId, { mode: key })
        }}
        spreadOffset={spreadOffset}
        onSpreadOffsetChange={(next) => {
          setSpreadOffset(next)
          saveBookPrefs(bookId, { spreadOffset: next })
        }}
        joinSpread={joinSpread}
        onJoinSpreadChange={(next) => {
          setJoinSpread(next)
          saveBookPrefs(bookId, { joinSpread: next })
        }}
        currentPage={currentPage}
        totalPages={totalPages}
        step={step}
        hasRight={hasRight}
        rightPage={rightPage}
        pageInput={pageInput}
        onPageInputChange={setPageInput}
        onPageInputCommit={goToPage}
        panel={panel}
        onTogglePanel={togglePanel}
        isMobilePhone={isMobilePhone}
        showShortcuts={showShortcuts}
        onToggleShortcuts={() => setShowShortcuts((v) => !v)}
        onBack={goBack}
        isFavorite={isFavorite('book', bookId)}
        onToggleFavorite={() => void runFavorite(() => toggleFavorite('book', bookId))}
        onBookmarkPage={() => {
          setPendingBookmark({ page: currentPage })
          setPendingLabel('')
        }}
        onShowDetails={() => setPanel('details')}
        onExport={canExport ? openExport : undefined}
        onFileChanged={({ action }) => {
          // A deleted book has nothing left to render, and a moved one is served
          // from a path this view already resolved, so both leave the reader.
          // A rename is safe to stay on: the record — and so every page URL,
          // which is keyed by id — is unchanged.
          if (action === 'delete' || action === 'move') goBack()
        }}
        zoom={zoom}
        canZoomIn={canZoomIn}
        canZoomOut={canZoomOut}
        isZoomed={isZoomed}
        onZoomIn={zoomIn}
        onZoomOut={zoomOut}
        onResetZoom={resetZoom}
      />

      {favoriteError && (
        <p
          role="alert"
          style={{
            margin: 0,
            padding: '4px 12px',
            fontSize: 12,
            color: 'var(--danger)',
            borderBottom: '1px solid var(--border)',
          }}
        >
          {favoriteError}
        </p>
      )}

      {/* Where the reader is, said again whenever the page turns. */}
      {mode !== 'pdf' && totalPages > 0 && (
        <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
          {pageStatus}
        </div>
      )}
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>
      {mode !== 'pdf' && (
        <PageTextForScreenReaders
          pages={pagesShown.map((page) => ({ page, text: pageTextCacheRef.current[page] }))}
          totalPages={totalPages}
        />
      )}

      {/* Content + optional sidebar */}
      {/* On a phone the cut-out stage keeps the page on screen with the export
          panel docked beneath it, so the row stacks instead. */}
      <div
        style={{
          flex: 1,
          minHeight: 0,
          overflow: 'hidden',
          display: 'flex',
          flexDirection: isMobilePhone && showStage ? 'column' : 'row',
        }}
      >
        {/* On a phone an open panel takes the whole viewport, so the page is
            hidden rather than squeezed beside it. `display: none` keeps the
            component mounted, so zoom, pan and the preload caches survive
            opening a panel and closing it again. */}
        <div
          ref={contentRef}
          style={{
            flex: 1,
            overflow: 'hidden',
            // Hidden rather than unmounted behind the cut-out stage too, so its
            // wheel listener and preload caches are intact on the way back.
            display: (isMobilePhone && panel) || showStage ? 'none' : 'flex',
            background: 'var(--bg-deep)',
            // The in-app PDF viewer scrolls natively and handles its own pinch.
            touchAction: pdfInApp ? 'auto' : 'none',
          }}
          onTouchStart={handleTouchStart}
          onTouchMove={handleTouchMove}
          onTouchEnd={handleTouchEnd}
          onMouseDown={handleMouseDown}
        >
          {pdfInApp ? (
            <Suspense fallback={<PageLoader />}>
              <PdfDocumentViewer
                url={mediaUrl(`/books/${bookId}/file`)}
                title={book.title}
                filename={book.filename || `${book.title}.pdf`}
                page={currentPage}
                onPageChange={followPdfPage}
                onDirtyChange={(dirty) => {
                  pdfDirtyRef.current = dirty
                }}
              />
            </Suspense>
          ) : pdfInFrame ? (
            // A new frame for each page: pointing this one at another page adds a
            // step of its own to the browser's history.
            <iframe
              key={currentPage}
              src={mediaUrl(`/books/${bookId}/file`) + `#page=${currentPage}`}
              style={{ width: '100%', height: '100%', border: 'none' }}
              title={book.title}
            />
          ) : mode === 'spread' ? (
            <SpreadPage
              bookId={bookId}
              currentPage={currentPage}
              rightPage={rightPage}
              hasRight={hasRight}
              wordsCacheRef={wordsCacheRef}
              getAlt={getAlt}
              zoom={zoom}
              pan={pan}
              axisRef={axisRef}
              directionRef={directionRef}
              activeSearchQuery={activeSearchQuery}
              activeHighlight={activeHighlight}
              renderWidth={renderWidth}
              pageUrl={pageUrl}
              joined={joinSpread}
              renderTiles={renderTiles}
            />
          ) : (
            <SinglePage
              bookId={bookId}
              currentPage={currentPage}
              wordsCacheRef={wordsCacheRef}
              getAlt={getAlt}
              zoom={zoom}
              pan={pan}
              axisRef={axisRef}
              directionRef={directionRef}
              activeSearchQuery={activeSearchQuery}
              activeHighlight={activeHighlight}
              renderWidth={renderWidth}
              pageUrl={pageUrl}
              renderTiles={renderTiles}
            />
          )}
        </div>

        {showStage && (
          <CutoutStage exporter={exporter} pageUrl={pageUrl} zoom={zoom} getAlt={getAlt} />
        )}

        {panel === 'toc' && (
          <TocSidebar
            bookId={bookId}
            currentPage={currentPage}
            onGoToPage={(page: number) => {
              jumpToPage(page)
            }}
            onClose={() => setPanel(null)}
          />
        )}
        {panel === 'search' && (
          <SearchSidebar
            bookId={bookId}
            onGoToPage={(page: number, q?: string) => {
              setActiveSearchQuery(q || null)
              jumpToPage(page)
            }}
            onClose={() => {
              setActiveSearchQuery(null)
              setPanel(null)
            }}
          />
        )}
        {panel === 'bookmarks' && (
          <BookmarkSidebar
            bookId={bookId}
            currentPage={currentPage}
            refreshKey={bookmarkRefreshKey}
            onGoToPage={(page: number, text?: string | null) => {
              setActiveHighlight(text || null)
              jumpToPage(page)
            }}
            onClose={() => setPanel(null)}
          />
        )}
        {panel === 'export' && (
          <ExportSidebar
            exporter={exporter}
            title={book.title}
            totalPages={totalPages}
            currentPage={currentPage}
            isSpread={mode === 'spread'}
            spreadOffset={spreadOffset}
            tocPath={isDocumentBook(book) ? `/books/${bookId}/toc` : undefined}
            pageUrl={pageUrl}
            sourcePath={book.relative_path}
            onShowPage={(page: number) => {
              jumpToPage(page)
            }}
            onClose={() => setPanel(null)}
          />
        )}
        {panel === 'details' && (
          <DetailsSidebar
            book={book}
            onSave={(updated: Book) => setBook(updated)}
            onEditingChange={setEditingDetails}
            onClose={() => setPanel(null)}
          />
        )}
      </div>

      {selectionPopup && !pendingBookmark && (
        <SelectionPopup
          selectionPopup={selectionPopup}
          onBookmark={(page, text) => {
            setPendingBookmark({ page, selectedText: text })
            setPendingLabel('')
          }}
        />
      )}

      {pendingBookmark && (
        <BookmarkDialog
          pendingBookmark={pendingBookmark}
          pendingLabel={pendingLabel}
          pendingNotes={pendingNotes}
          onLabelChange={setPendingLabel}
          onNotesChange={setPendingNotes}
          onSave={saveBookmark}
          error={bookmarkError}
          saving={bookmarkSaving}
          onClose={() => {
            setBookmarkError('')
            setPendingBookmark(null)
            setPendingNotes('')
            setSelectionPopup(null)
          }}
        />
      )}
    </div>
  )
}
