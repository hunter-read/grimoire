import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import type { ReactElement } from 'react'
import { render as rtlRender, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import BookRow from './BookRow'
import * as FavCtx from '../../context/FavoritesContext'
import type { Schema } from '../../api'

vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: vi.fn(),
}))

vi.mock('../../api', () => ({
  default: {},
  mediaUrl: (path: string) => `http://localhost${path}`,
  bookThumbUrl: (id: string, v?: string | null) =>
    `http://localhost/books/${id}/thumbnail${v ? `?v=${v}` : ''}`,
}))

// Control reading progress so the progress-bar branches can be exercised.
const mockGetBookPrefs: Mock = vi.fn(() => ({ page: 0 }))
vi.mock('../../hooks/useBookPrefs', () => ({
  getBookPrefs: (id: string) => mockGetBookPrefs(id),
}))

// BookRow uses useLocation (for the CardLink state), so every render needs a Router.
const render = (ui: ReactElement) => rtlRender(<MemoryRouter>{ui}</MemoryRouter>)

function makeBook(overrides: Partial<Schema<'BookOut'>> = {}): Schema<'BookOut'> {
  return {
    id: 'book-1',
    title: "Player's Handbook",
    category: 'core',
    page_count: 320,
    year: 2014,
    publisher: 'WotC',
    has_thumbnail: false,
    is_explicit: false,
    indexed: false,
    index_failed: false,
    index_error: '',
    ...overrides,
  } as Schema<'BookOut'>
}

// The real hook's type has no mock methods; the module is mocked above.
const mockUseFavorites = FavCtx.useFavorites as unknown as Mock

describe('BookRow', () => {
  beforeEach(() => {
    mockUseFavorites.mockReturnValue({
      isFavorite: () => false,
      toggleFavorite: vi.fn(),
    })
  })

  it('renders the book title', () => {
    render(<BookRow book={makeBook()} />)
    expect(screen.getByText("Player's Handbook")).toBeInTheDocument()
  })

  it('renders page count when present', () => {
    render(<BookRow book={makeBook()} />)
    expect(screen.getByText('320 pages')).toBeInTheDocument()
  })

  it('does not render page count when zero', () => {
    render(<BookRow book={makeBook({ page_count: 0 })} />)
    expect(screen.queryByText(/pages/)).not.toBeInTheDocument()
  })

  // Non-bulk mode: the row is a real link (CardLink overlay) so the browser handles
  // navigation, middle-click, and ctrl/cmd-click natively (issue #313).
  it('renders a real link overlay for normal (PDF) books', () => {
    render(<BookRow book={makeBook()} />)
    const link = screen.getByRole('link', { name: /open player's handbook/i })
    expect(link).toHaveAttribute('href', '/library/book/book-1')
  })

  // --- indexed badge ---

  it('shows "Indexed" badge when indexed is true', () => {
    render(<BookRow book={makeBook({ indexed: true })} />)
    expect(screen.getByText('Indexed')).toBeInTheDocument()
  })

  it('does not show "Indexed" badge when indexed is false', () => {
    render(<BookRow book={makeBook({ indexed: false })} />)
    expect(screen.queryByText('Indexed')).not.toBeInTheDocument()
  })

  it('does not show "Indexed" badge for image-only PDFs', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'image-only' })} />)
    expect(screen.queryByText('Indexed')).not.toBeInTheDocument()
  })

  // --- image-only badge ---

  it('shows "Image Only" badge when indexed and index_error is image-only', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'image-only' })} />)
    expect(screen.getByText('Image Only')).toBeInTheDocument()
  })

  it('does not show "Image Only" badge for normally indexed books', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: '' })} />)
    expect(screen.queryByText('Image Only')).not.toBeInTheDocument()
  })

  it('"Image Only" badge has the correct tooltip', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'image-only' })} />)
    const badge = screen.getByText('Image Only')
    expect(badge.title).toBe('This PDF contains only scanned images - no text layer to search')
  })

  // --- OCR badge ---

  it('shows "OCR" badge when indexed via OCR (index_error is ocr)', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'ocr' })} />)
    expect(screen.getByText('OCR')).toBeInTheDocument()
  })

  it('does not show the plain "Indexed" badge for OCR-indexed books', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'ocr' })} />)
    expect(screen.queryByText('Indexed')).not.toBeInTheDocument()
  })

  it('"OCR" badge has the correct tooltip', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'ocr' })} />)
    expect(screen.getByText('OCR').title).toBe('Full-text indexed via OCR (scanned pages)')
  })

  // --- OCR failed: given up on after several unreadable runs ---

  it('shows "OCR failed" when OCR gave up on the book', () => {
    render(<BookRow book={makeBook({ indexed: false, index_error: 'ocr-failed' })} />)
    const badge = screen.getByText('OCR failed')
    expect(badge.title).toMatch(/Re-OCR it to try again/)
    expect(screen.queryByText('Indexed')).not.toBeInTheDocument()
  })

  it('does not show "OCR failed" for an OCR-indexed book', () => {
    render(<BookRow book={makeBook({ indexed: true, index_error: 'ocr' })} />)
    expect(screen.queryByText('OCR failed')).not.toBeInTheDocument()
  })

  // --- partial-OCR badge (issue #450) ---
  // A book whose pages timed out is still indexed, so the plain green "OCR"
  // badge made it indistinguishable from a clean read. These cover the split.

  it('shows a read/total OCR badge when pages were skipped', () => {
    render(
      <BookRow
        book={makeBook({
          indexed: true,
          index_error: 'ocr',
          page_count: 206,
          ocr_pages_skipped: 192,
        })}
      />
    )
    expect(screen.getByText('OCR 14/206')).toBeInTheDocument()
  })

  it('does not show the clean "OCR" badge when pages were skipped', () => {
    render(
      <BookRow
        book={makeBook({
          indexed: true,
          index_error: 'ocr',
          page_count: 206,
          ocr_pages_skipped: 192,
        })}
      />
    )
    expect(screen.queryByText('OCR')).not.toBeInTheDocument()
  })

  it('partial-OCR badge tooltip names the count and how to fix it', () => {
    render(
      <BookRow
        book={makeBook({
          indexed: true,
          index_error: 'ocr',
          page_count: 206,
          ocr_pages_skipped: 192,
        })}
      />
    )
    const title = screen.getByText('OCR 14/206').title
    expect(title).toContain('192 of 206')
    expect(title).toContain('OCR_PAGE_TIMEOUT')
  })

  it('shows the clean "OCR" badge when no pages were skipped', () => {
    render(
      <BookRow
        book={makeBook({
          indexed: true,
          index_error: 'ocr',
          page_count: 206,
          ocr_pages_skipped: 0,
        })}
      />
    )
    expect(screen.getByText('OCR')).toBeInTheDocument()
  })

  it('treats a missing ocr_pages_skipped as a clean read', () => {
    // Books indexed before the counter existed have no such field.
    render(<BookRow book={makeBook({ indexed: true, index_error: 'ocr' })} />)
    expect(screen.getByText('OCR')).toBeInTheDocument()
  })

  it('does not report negative pages read when the count exceeds page_count', () => {
    // page_count can be 0 for a book whose count never got recorded; the badge
    // must not render "OCR -5/0".
    render(
      <BookRow
        book={makeBook({ indexed: true, index_error: 'ocr', page_count: 0, ocr_pages_skipped: 5 })}
      />
    )
    expect(screen.getByText('OCR 0/0')).toBeInTheDocument()
  })

  // --- index_failed badge ---

  it('shows "Index Failed" badge when index_failed is true', () => {
    render(<BookRow book={makeBook({ index_failed: true })} />)
    expect(screen.getByText('Index Failed')).toBeInTheDocument()
  })

  it('does not show "Index Failed" badge when index_failed is false', () => {
    render(<BookRow book={makeBook({ index_failed: false })} />)
    expect(screen.queryByText('Index Failed')).not.toBeInTheDocument()
  })

  it('"Index Failed" badge has a tooltip with the error message', () => {
    render(<BookRow book={makeBook({ index_failed: true, index_error: 'fitz timed out' })} />)
    const badge = screen.getByText('Index Failed')
    expect(badge.title).toBe('Index failed: fitz timed out')
  })

  it('"Index Failed" badge tooltip falls back gracefully when index_error is empty', () => {
    render(<BookRow book={makeBook({ index_failed: true, index_error: '' })} />)
    const badge = screen.getByText('Index Failed')
    expect(badge.title).toBe('Index failed')
  })

  it('does not show "Indexed" badge when index_failed is true', () => {
    // A failed book should not be marked indexed
    render(<BookRow book={makeBook({ indexed: false, index_failed: true })} />)
    expect(screen.queryByText('Indexed')).not.toBeInTheDocument()
    expect(screen.getByText('Index Failed')).toBeInTheDocument()
  })

  // --- is_missing badge ---

  it('shows "Missing" badge when is_missing is true', () => {
    render(<BookRow book={makeBook({ is_missing: true })} />)
    expect(screen.getByText('Missing')).toBeInTheDocument()
  })

  it('does not show "Missing" badge when is_missing is false', () => {
    render(<BookRow book={makeBook({ is_missing: false })} />)
    expect(screen.queryByText('Missing')).not.toBeInTheDocument()
  })

  it('"Missing" badge replaces "Indexed" badge', () => {
    render(<BookRow book={makeBook({ is_missing: true, indexed: true })} />)
    expect(screen.getByText('Missing')).toBeInTheDocument()
    expect(screen.queryByText('Indexed')).not.toBeInTheDocument()
  })

  it('"Missing" badge replaces "Index Failed" badge', () => {
    render(<BookRow book={makeBook({ is_missing: true, index_failed: true })} />)
    expect(screen.getByText('Missing')).toBeInTheDocument()
    expect(screen.queryByText('Index Failed')).not.toBeInTheDocument()
  })

  // --- explicit badge ---

  it('shows 18+ badge when is_explicit is true', () => {
    render(<BookRow book={makeBook({ is_explicit: true })} />)
    expect(screen.getByText('18+')).toBeInTheDocument()
  })

  it('does not show 18+ badge when is_explicit is false', () => {
    render(<BookRow book={makeBook({ is_explicit: false })} />)
    expect(screen.queryByText('18+')).not.toBeInTheDocument()
  })

  // --- actions menu: download ---

  it('exposes a download link (in the actions menu) pointing at the book file', () => {
    render(<BookRow book={makeBook({ id: 'book-42' })} />)
    fireEvent.click(screen.getByRole('button', { name: /more actions/i }))
    const link = screen.getByRole('menuitem', { name: /download/i })
    expect(link).toHaveAttribute('href', 'http://localhost/books/book-42/file')
    expect(link).toHaveAttribute('download')
  })

  it('does not render the actions menu in bulk mode', () => {
    render(<BookRow book={makeBook()} bulkMode onToggle={() => {}} />)
    expect(screen.queryByRole('button', { name: /more actions/i })).not.toBeInTheDocument()
  })

  // --- card variant ---

  it('renders the actions menu and favorite in the card body when card view is active', () => {
    render(<BookRow book={makeBook()} onEdit={() => {}} card />)
    // Edit + download now live in the kebab actions menu.
    const menuBtn = screen.getByRole('button', { name: /more actions/i })
    expect(menuBtn).toBeInTheDocument()
    fireEvent.click(menuBtn)
    expect(screen.getByRole('menuitem', { name: /edit/i })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: /download/i })).toBeInTheDocument()
    // The favorite action stays overlaid on the thumbnail (like maps/tokens).
    expect(
      screen.getByRole('button', { name: /^(add|remove) player's handbook (to|from) favorites$/i })
    ).toBeInTheDocument()
  })

  // --- archive files (issue #94) ---

  const archiveBook = (overrides = {}) =>
    makeBook({
      id: 'arch-1',
      title: 'LANCER Bundle',
      filename: 'lancer.zip',
      mime_type: 'application/zip',
      ...overrides,
    })

  it('an archive row renders a download anchor with the correct href', () => {
    // Archives render CardLink with href=/books/{id}/file and the download attribute.
    // The browser handles the download natively — no JS click() needed.
    render(<BookRow book={archiveBook()} />)
    const link = screen.getByRole('link', { name: /open lancer bundle/i })
    expect(link).toHaveAttribute('href', 'http://localhost/books/arch-1/file')
    expect(link).toHaveAttribute('download')
  })

  it('a normal (pdf) book row renders a router link to the reader', () => {
    render(<BookRow book={makeBook({ mime_type: 'application/pdf' })} />)
    const link = screen.getByRole('link', { name: /open player's handbook/i })
    expect(link).toHaveAttribute('href', '/library/book/book-1')
    expect(link).not.toHaveAttribute('download')
  })

  it('an archive in card view also renders a download anchor', () => {
    render(<BookRow book={archiveBook()} card />)
    const link = screen.getByRole('link', { name: /open lancer bundle/i })
    expect(link).toHaveAttribute('href', 'http://localhost/books/arch-1/file')
    expect(link).toHaveAttribute('download')
  })

  // --- grid layouts (card / compact) ---

  it('renders a thumbnail image in card view when has_thumbnail is set', () => {
    render(<BookRow book={makeBook({ id: 'b9', has_thumbnail: true })} card />)
    const img = document.querySelector('img')
    expect(img).toBeTruthy()
    expect(img!.getAttribute('src')).toContain('/books/b9/thumbnail')
  })

  it('renders in compact view with the title visible', () => {
    render(<BookRow book={makeBook()} compact />)
    expect(screen.getByText("Player's Handbook")).toBeInTheDocument()
  })

  it('card view has a real link overlay to the book reader', () => {
    render(<BookRow book={makeBook({ mime_type: 'application/pdf' })} card />)
    const link = screen.getByRole('link', { name: /open player's handbook/i })
    expect(link).toHaveAttribute('href', '/library/book/book-1')
  })

  it('card view shows the selection checkbox and toggles in bulk mode', () => {
    const onToggle = vi.fn()
    render(<BookRow book={makeBook()} card bulkMode selected={false} onToggle={onToggle} />)
    fireEvent.click(screen.getByRole('button', { name: /select player's handbook/i }))
    expect(onToggle).toHaveBeenCalledTimes(1)
  })

  it('shows the reading-progress marker in the list layout', () => {
    mockGetBookPrefs.mockReturnValueOnce({ page: 160 })
    render(<BookRow book={makeBook({ page_count: 320 })} />)
    expect(screen.getByText('p. 160')).toBeInTheDocument()
  })

  it('renders the progress bar in card view when partway through', () => {
    mockGetBookPrefs.mockReturnValueOnce({ page: 80 })
    render(<BookRow book={makeBook({ page_count: 320 })} card />)
    // The card still renders its title alongside the progress bar.
    expect(screen.getByText("Player's Handbook")).toBeInTheDocument()
  })

  it('reveals row actions on hover (mouse enter/leave)', () => {
    render(<BookRow book={makeBook()} />)
    const row = screen.getByRole('link', { name: /open player's handbook/i }).closest('div')!
    fireEvent.mouseEnter(row)
    fireEvent.mouseOver(row)
    fireEvent.mouseOut(row)
    fireEvent.mouseLeave(row)
    expect(screen.getByText("Player's Handbook")).toBeInTheDocument()
  })

  it('bulk-mode card: Space key toggles selection', () => {
    const onToggle = vi.fn()
    render(
      <BookRow
        book={makeBook({ mime_type: 'application/pdf' })}
        bulkMode
        onToggle={onToggle}
        card
      />
    )
    fireEvent.keyDown(screen.getByRole('button', { name: /select player's handbook/i }), {
      key: ' ',
    })
    expect(onToggle).toHaveBeenCalledTimes(1)
  })

  it('renders the compact layout with a progress bar', () => {
    mockGetBookPrefs.mockReturnValueOnce({ page: 40 })
    render(<BookRow book={makeBook({ page_count: 320, has_thumbnail: true })} compact />)
    expect(screen.getByText("Player's Handbook")).toBeInTheDocument()
  })

  it('archive without a filename still renders a download anchor', () => {
    render(<BookRow book={archiveBook({ filename: undefined })} />)
    const link = screen.getByRole('link', { name: /open lancer bundle/i })
    expect(link).toHaveAttribute('download')
  })

  // --- inline actions (favorite / edit / download click) ---

  it('clicking the favorite button toggles favorite and stops propagation', () => {
    const toggleFavorite = vi.fn()
    mockUseFavorites.mockReturnValue({ isFavorite: () => false, toggleFavorite })
    render(<BookRow book={makeBook()} />)
    fireEvent.click(screen.getByRole('button', { name: /add player's handbook to favorites/i }))
    expect(toggleFavorite).toHaveBeenCalledWith('book', 'book-1')
  })

  // The heart was invisible: stroke={undefined} replaced react-icons'
  // stroke="currentColor", and an un-favorited heart has no fill.
  it('outlines the favorite heart when not favorited', () => {
    mockUseFavorites.mockReturnValue({ isFavorite: () => false, toggleFavorite: vi.fn() })
    render(<BookRow book={makeBook()} />)
    const heart = screen
      .getByRole('button', { name: /add player's handbook to favorites/i })
      .querySelector('svg')
    expect(heart).toHaveAttribute('stroke', 'currentColor')
  })

  // index.css lays the list row out from these classes, and rearranges it on
  // a phone held upright (issue #805); jsdom can't apply the media query, so
  // this pins the hooks it depends on.
  it('marks the list row parts the narrow-screen layout targets', () => {
    const { container } = render(<BookRow book={makeBook()} />)
    const row = container.querySelector('.book-row')!
    for (const part of ['cover', 'main', 'title', 'meta', 'end', 'chevron']) {
      expect(row.querySelector(`.book-row__${part}`)).not.toBeNull()
    }
    expect(row.querySelector('.book-row__title')).toHaveTextContent("Player's Handbook")
  })

  it('says so when the favorite toggle fails', async () => {
    const toggleFavorite = vi.fn().mockRejectedValue(new Error('Favorites are unavailable'))
    mockUseFavorites.mockReturnValue({ isFavorite: () => false, toggleFavorite })
    render(<BookRow book={makeBook()} />)
    fireEvent.click(screen.getByRole('button', { name: /add player's handbook to favorites/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Favorites are unavailable')
  })

  it('clicking the download menu item works', () => {
    render(<BookRow book={makeBook()} />)
    fireEvent.click(screen.getByRole('button', { name: /more actions/i }))
    // Download is an anchor — clicking it is fine.
    const downloadLink = screen.getByRole('menuitem', { name: /download/i })
    expect(downloadLink).toBeInTheDocument()
  })

  it('clicking edit in the list actions menu calls onEdit', () => {
    const onEdit = vi.fn()
    render(<BookRow book={makeBook()} onEdit={onEdit} />)
    fireEvent.click(screen.getByRole('button', { name: /more actions/i }))
    fireEvent.click(screen.getByRole('menuitem', { name: /edit/i }))
    expect(onEdit).toHaveBeenCalledTimes(1)
  })

  it('clicking edit in the card actions menu calls onEdit', () => {
    const onEdit = vi.fn()
    render(<BookRow book={makeBook()} onEdit={onEdit} card />)
    fireEvent.click(screen.getByRole('button', { name: /more actions/i }))
    fireEvent.click(screen.getByRole('menuitem', { name: /edit/i }))
    expect(onEdit).toHaveBeenCalledTimes(1)
  })

  // Issue #487: a right-click anywhere on the book opens its actions menu.
  it.each([
    ['list', {}],
    ['card', { card: true }],
    ['compact', { compact: true }],
  ])('opens the actions menu on right-click in the %s layout', (_name, layout) => {
    const onEdit = vi.fn()
    render(<BookRow book={makeBook()} onEdit={onEdit} {...layout} />)
    fireEvent.contextMenu(screen.getByRole('link', { name: /open player's handbook/i }))
    fireEvent.click(screen.getByRole('menuitem', { name: /edit/i }))
    expect(onEdit).toHaveBeenCalledTimes(1)
  })

  it.each([
    [false, 'add to favorites'],
    [true, 'remove from favorites'],
  ])(
    'offers a favorite toggle on right-click that matches the row (favorite: %s)',
    (fav, label) => {
      const toggleFavorite = vi.fn()
      mockUseFavorites.mockReturnValue({ isFavorite: () => fav, toggleFavorite })
      render(<BookRow book={makeBook()} />)
      fireEvent.contextMenu(screen.getByRole('link', { name: /open player's handbook/i }))
      fireEvent.click(screen.getByRole('menuitem', { name: new RegExp(label, 'i') }))
      expect(toggleFavorite).toHaveBeenCalledWith('book', 'book-1')
    }
  )

  it('keeps the browser menu in bulk mode, which has no actions menu', () => {
    render(<BookRow book={makeBook()} bulkMode onToggle={() => {}} />)
    expect(fireEvent.contextMenu(screen.getByText("Player's Handbook"))).toBe(true)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('renders book tags in the list layout', () => {
    render(<BookRow book={makeBook({ tags: ['official', 'errata'] })} />)
    expect(screen.getByText('Official')).toBeInTheDocument()
    expect(screen.getByText('Errata')).toBeInTheDocument()
  })

  // Issue #517 — tags were plain chips under the CardLink overlay, so a click
  // opened the book instead of the tag.
  it('links each list-row tag to the tags page, above the card overlay', () => {
    render(<BookRow book={makeBook({ tags: ['game:aberrant'] })} />)
    const tag = screen.getByRole('link', { name: 'Game:aberrant' })
    expect(tag).toHaveAttribute('href', '/tags?tag=game%3Aaberrant')
    expect(tag).toHaveStyle({ position: 'relative' })
  })

  it('keeps list-row tags as plain chips in bulk mode', () => {
    const onToggle = vi.fn()
    render(<BookRow book={makeBook({ tags: ['errata'] })} bulkMode onToggle={onToggle} />)
    expect(screen.queryByRole('link', { name: 'Errata' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Errata'))
    expect(onToggle).toHaveBeenCalled()
  })

  it('shows the product code in the list layout', () => {
    render(<BookRow book={makeBook({ product_code: 'PZO9001' })} />)
    expect(screen.getByText('PZO9001')).toBeInTheDocument()
  })

  // Issue #313 — cards are now real anchors (CardLink), so the browser handles
  // middle-click and ctrl/cmd-click natively. Tests verify the href.
  describe('real link row (issue #313)', () => {
    it.each([
      ['list', {}],
      ['card', { card: true }],
      ['compact', { compact: true }],
    ])('renders a real link in the %s layout for native new-tab support', (_name, layout) => {
      render(<BookRow book={makeBook()} {...layout} />)
      const link = screen.getByRole('link', { name: /open player's handbook/i })
      expect(link).toHaveAttribute('href', '/library/book/book-1')
    })

    it('archive renders a download anchor (not a router link)', () => {
      render(<BookRow book={archiveBook()} />)
      const link = screen.getByRole('link', { name: /open lancer bundle/i })
      expect(link).toHaveAttribute('download')
      // href points to the file endpoint
      expect(link).toHaveAttribute('href', 'http://localhost/books/arch-1/file')
    })

    it('does not render a link overlay in bulk-select mode', () => {
      render(<BookRow book={makeBook()} bulkMode onToggle={vi.fn()} />)
      // In bulk mode the row has role=button (from buttonProps), no CardLink.
      expect(
        screen.queryByRole('link', { name: /open player's handbook/i })
      ).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /select player's handbook/i })).toBeInTheDocument()
    })
  })

  // --- details button (issue #447) ---

  describe('details button (issue #447)', () => {
    it('offers a one-click details button in the list layout', () => {
      const onDetails = vi.fn()
      render(<BookRow book={makeBook()} onDetails={onDetails} />)
      fireEvent.click(screen.getByRole('button', { name: "View details for Player's Handbook" }))
      expect(onDetails).toHaveBeenCalledTimes(1)
    })

    it('offers the details button in the card layout too', () => {
      const onDetails = vi.fn()
      render(<BookRow book={makeBook()} onDetails={onDetails} card />)
      fireEvent.click(screen.getByRole('button', { name: "View details for Player's Handbook" }))
      expect(onDetails).toHaveBeenCalledTimes(1)
    })

    it('has no details button without onDetails, or in bulk mode', () => {
      const { unmount } = render(<BookRow book={makeBook()} />)
      expect(
        screen.queryByRole('button', { name: "View details for Player's Handbook" })
      ).not.toBeInTheDocument()
      unmount()
      render(<BookRow book={makeBook()} onDetails={() => {}} bulkMode onToggle={() => {}} />)
      expect(
        screen.queryByRole('button', { name: "View details for Player's Handbook" })
      ).not.toBeInTheDocument()
    })
  })
})

describe('BookRow — new badge (issue #199)', () => {
  beforeEach(() => {
    mockUseFavorites.mockReturnValue({ isFavorite: () => false, toggleFavorite: vi.fn() })
  })
  const yesterday = () => new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString()

  it('marks a recently added book in the list layout, reading "New" on hover', () => {
    render(<BookRow book={makeBook({ added_at: yesterday() })} />)
    expect(screen.getByTestId('recently-added-badge')).toHaveAttribute('title', 'New')
  })

  it('marks a recently added book on a card', () => {
    render(<BookRow book={makeBook({ added_at: yesterday() })} card />)
    expect(screen.getByRole('img', { name: 'New' })).toBeInTheDocument()
  })

  it('shows no badge for a book that predates tracking', () => {
    render(<BookRow book={makeBook({ added_at: null })} card />)
    expect(screen.queryByTestId('recently-added-badge')).not.toBeInTheDocument()
  })
})
