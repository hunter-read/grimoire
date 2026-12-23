import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { useRef } from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import BookActionsMenu from './BookActionsMenu'
import type { Schema } from '../../api'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string) => k }),
}))

const mockPost: Mock = vi.fn(() => Promise.resolve({}))
const mockGet: Mock = vi.fn(() => Promise.resolve({}))
const mockCampaignList: Mock = vi.fn(() => Promise.resolve([]))
vi.mock('../../api', () => ({
  default: {
    post: (...args: unknown[]) => mockPost(...args),
    get: (...args: unknown[]) => mockGet(...args),
  },
  mediaUrl: (path: string) => `http://localhost${path}`,
  // Used by AddToCampaignModal, which the "add to campaign" item opens.
  campaigns: {
    list: (...args: unknown[]) => mockCampaignList(...args),
    bulkAddResources: vi.fn(() => Promise.resolve([])),
  },
}))

let mockHideCampaigns = false
// The file-action group is gated on both of these, so tests drive them.
let mockLibraryWritable = false
let mockRole = 'gm'
vi.mock('../../context/UISettingsContext', () => ({
  useUISettings: () => ({
    hide_campaigns: mockHideCampaigns,
    library_writable: mockLibraryWritable,
  }),
}))

let mockFavorite = false
const mockToggleFavorite: Mock = vi.fn()
vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: () => ({
    isFavorite: () => mockFavorite,
    toggleFavorite: (...args: unknown[]) => mockToggleFavorite(...args),
  }),
}))

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', role: mockRole } }),
}))

// Reading progress is per-user browser state; mocked so the reset item's
// visibility is driven by the test rather than by leftover localStorage.
const mockGetBookPrefs: Mock = vi.fn(() => ({}))
const mockSaveBookPrefs: Mock = vi.fn()
vi.mock('../../hooks/useBookPrefs', () => ({
  getBookPrefs: (...args: unknown[]) => mockGetBookPrefs(...args),
  saveBookPrefs: (...args: unknown[]) => mockSaveBookPrefs(...args),
}))

let mockCanShare = false
vi.mock('../share/useCanShare', () => ({ default: () => mockCanShare }))
vi.mock('../share/ShareLinkDialog', () => ({
  default: ({
    resourceType,
    resourceId,
    onClose,
  }: {
    resourceType: string
    resourceId: string
    onClose: () => void
  }) => (
    <div>
      <span>{`share-dialog:${resourceType}:${resourceId}`}</span>
      <button onClick={onClose}>close-share</button>
    </div>
  ),
}))

function makeBook(overrides: Record<string, unknown> = {}): Schema<'BookOut'> {
  return {
    id: 'b1',
    mime_type: 'application/pdf',
    index_error: '',
    indexed: true,
    index_failed: false,
    can_reocr: false,
    ...overrides,
  } as unknown as Schema<'BookOut'>
}

function renderMenu(book: Record<string, unknown> = {}, props: Record<string, unknown> = {}) {
  return render(<BookActionsMenu book={makeBook(book)} onEdit={() => {}} {...props} />)
}

describe('BookActionsMenu', () => {
  beforeEach(() => {
    mockPost.mockClear()
    mockPost.mockResolvedValue({})
    mockCampaignList.mockClear()
    mockCampaignList.mockResolvedValue([])
    mockHideCampaigns = false
    mockLibraryWritable = false
    mockRole = 'gm'
    mockGetBookPrefs.mockReturnValue({})
    mockSaveBookPrefs.mockClear()
    mockFavorite = false
    mockToggleFavorite.mockClear()
    mockCanShare = false
  })

  // Issue #541: the same share dialog as the reader, from the library's menu.
  describe('share', () => {
    it('is hidden from someone who may not create share links', () => {
      renderMenu()
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      expect(screen.queryByRole('menuitem', { name: 'share.button' })).toBeNull()
    })

    it('opens the share dialog for this book and closes the menu', () => {
      mockCanShare = true
      renderMenu({ id: 'b7', title: 'Core Rules' })
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      fireEvent.click(screen.getByRole('menuitem', { name: 'share.button' }))
      expect(screen.getByText('share-dialog:book:b7')).toBeInTheDocument()
      expect(screen.queryByRole('menu')).toBeNull()
      fireEvent.click(screen.getByText('close-share'))
      expect(screen.queryByText('share-dialog:book:b7')).toBeNull()
    })

    // The menu sits in a row whose click opens the reader; clicks inside the
    // dialog must not reach it.
    it('keeps clicks in the dialog from reaching the book row', () => {
      mockCanShare = true
      const onRowClick = vi.fn()
      render(
        <div onClick={onRowClick}>
          <BookActionsMenu book={makeBook()} onEdit={() => {}} />
        </div>
      )
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      fireEvent.click(screen.getByRole('menuitem', { name: 'share.button' }))
      onRowClick.mockClear()
      fireEvent.click(screen.getByText('share-dialog:book:b1'))
      expect(onRowClick).not.toHaveBeenCalled()
    })
  })

  describe('favorite', () => {
    const item = () => screen.getByTestId('book-toggle-favorite')
    const heart = () => item().querySelector('svg')

    it('offers to add a book that is not a favorite, with an empty heart', () => {
      renderMenu()
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      expect(item()).toHaveTextContent('common.addToFavorites')
      expect(heart()).toHaveAttribute('fill', 'none')
    })

    it('offers to remove a favorite, with a filled heart', () => {
      mockFavorite = true
      renderMenu()
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      expect(item()).toHaveTextContent('common.removeFromFavorites')
      expect(heart()).toHaveAttribute('fill', 'var(--gold)')
    })

    it('toggles this book and closes the menu', async () => {
      renderMenu({ id: 'b5' })
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      fireEvent.click(item())
      expect(mockToggleFavorite).toHaveBeenCalledWith('book', 'b5')
      await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument())
    })

    it('stays open and says why when the toggle fails', async () => {
      mockToggleFavorite.mockRejectedValueOnce(new Error('Favorites are unavailable'))
      renderMenu({ id: 'b5' })
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      fireEvent.click(item())
      expect(await screen.findByRole('alert')).toHaveTextContent('Favorites are unavailable')
      expect(screen.getByRole('menu')).toBeInTheDocument()
    })

    it('is offered to a player too', () => {
      mockRole = 'player'
      renderMenu({}, { onEdit: undefined })
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      expect(item()).toBeInTheDocument()
    })
  })

  it('is collapsed until the trigger is clicked', () => {
    renderMenu()
    expect(screen.queryByRole('menuitem', { name: 'bookActions.edit' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.getByRole('menuitem', { name: 'bookActions.edit' })).toBeInTheDocument()
  })

  describe('reset reading progress', () => {
    it('is hidden when the book has no saved page', () => {
      renderMenu()
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      expect(screen.queryByTestId('book-reset-progress')).not.toBeInTheDocument()
    })

    it('clears the saved page and confirms in place', () => {
      mockGetBookPrefs.mockReturnValue({ page: 12 })
      renderMenu({ id: 'book-9' })
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      fireEvent.click(screen.getByTestId('book-reset-progress'))
      expect(mockSaveBookPrefs).toHaveBeenCalledWith('book-9', { page: null })
      expect(screen.getByTestId('book-reset-progress')).toHaveTextContent(
        'bookActions.progressReset'
      )
    })

    it('is offered to a player, who has no edit rights but owns their progress', () => {
      mockGetBookPrefs.mockReturnValue({ page: 3 })
      mockRole = 'player'
      renderMenu({}, { onEdit: undefined })
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      expect(screen.queryByRole('menuitem', { name: 'bookActions.edit' })).not.toBeInTheDocument()
      expect(screen.getByTestId('book-reset-progress')).toBeInTheDocument()
    })
  })

  it('portals the menu to document.body so it escapes the row clip', () => {
    const { container } = renderMenu()
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    // The menu renders outside the component subtree (into body).
    expect(container.querySelector('[role="menu"]')).toBeNull()
    expect(screen.getByRole('menu')).not.toBeNull()
  })

  it('calls onEdit when the edit item is clicked', () => {
    const onEdit = vi.fn()
    renderMenu({}, { onEdit })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.edit' }))
    expect(onEdit).toHaveBeenCalledTimes(1)
  })

  it('exposes a download link to the book file', () => {
    renderMenu({ id: 'b7' })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    const link = screen.getByRole('menuitem', { name: 'bookActions.download' })
    expect(link).toHaveAttribute('href', 'http://localhost/books/b7/file')
    expect(link).toHaveAttribute('download')
  })

  // --- add to campaign ---

  it('opens the add-to-campaign modal for just this book', async () => {
    mockCampaignList.mockResolvedValue([
      { id: 'c1', name: 'Curse of Strahd', viewer_can_manage: true },
    ])
    renderMenu({ id: 'b9' })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'resources.addToCampaign' }))
    // The modal loads the user's campaigns and offers this one book.
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    await waitFor(() => expect(mockCampaignList).toHaveBeenCalled())
    expect(screen.getByRole('option', { name: 'Curse of Strahd' })).toBeInTheDocument()
  })

  it('keeps the modal open after the menu closes', async () => {
    mockCampaignList.mockResolvedValue([{ id: 'c1', name: 'Camp', viewer_can_manage: true }])
    renderMenu()
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'resources.addToCampaign' }))
    // The menu itself is dismissed, but the modal it opened stays up.
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('does not let modal clicks reach the surrounding row', async () => {
    // The menu lives inside a book row whose click handler opens the reader.
    // React portals still bubble through the React tree, so without an explicit
    // stopPropagation every click in the modal would also open the book.
    mockCampaignList.mockResolvedValue([{ id: 'c1', name: 'Camp', viewer_can_manage: true }])
    const onRowClick = vi.fn()
    render(
      <div onClick={onRowClick}>
        <BookActionsMenu book={makeBook()} onEdit={() => {}} />
      </div>
    )
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'resources.addToCampaign' }))
    const dialog = await screen.findByRole('dialog')
    onRowClick.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'common.cancel' }))
    expect(onRowClick).not.toHaveBeenCalled()
    expect(dialog).not.toBeInTheDocument()
  })

  it('is available to non-editors, unlike edit', () => {
    renderMenu({}, { onEdit: undefined })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.edit' })).not.toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'resources.addToCampaign' })).toBeInTheDocument()
  })

  it('hides the item when campaigns are hidden in UI settings', () => {
    mockHideCampaigns = true
    renderMenu()
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(
      screen.queryByRole('menuitem', { name: 'resources.addToCampaign' })
    ).not.toBeInTheDocument()
    // The rest of the menu is unaffected.
    expect(screen.getByRole('menuitem', { name: 'bookActions.download' })).toBeInTheDocument()
  })

  // --- text-layer PDF: re-scan ---

  it('shows a re-scan item for text-layer PDFs and posts to /rescan', async () => {
    renderMenu({ id: 'b2', index_error: '' })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.reocr' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.rescan' }))
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/books/b2/rescan'))
  })

  it('shows an error when the re-scan request fails', async () => {
    mockPost.mockRejectedValueOnce(new Error('boom'))
    renderMenu({ id: 'b3', index_error: '' })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.rescan' }))
    await waitFor(() => expect(screen.getByText('bookActions.rescanError')).toBeInTheDocument())
  })

  it('shows re-scan (not re-OCR) for an index-failed OCR book and posts to /rescan', async () => {
    // A failed OCR book keeps an error message in index_error, but the server
    // reports can_reocr: false for it: it must recover through the full re-scan flow.
    renderMenu({ id: 'b8', indexed: false, index_failed: true, index_error: 'ocr open failed: x' })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.reocr' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.rescan' }))
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/books/b8/rescan'))
  })

  it('hides re-index items for a never-indexed / still-pending book', () => {
    renderMenu({ indexed: false, index_failed: false })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.rescan' })).not.toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'bookActions.reocr' })).not.toBeInTheDocument()
    // download stays available regardless
    expect(screen.getByRole('menuitem', { name: 'bookActions.download' })).toBeInTheDocument()
  })

  // --- image-only / OCR PDF: re-OCR with DPI ---
  // The server decides (`can_reocr`); the menu never re-derives it from index_error.

  it('shows a re-OCR item (not re-scan) for OCR books', () => {
    renderMenu({ index_error: 'ocr', can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.getByRole('menuitem', { name: 'bookActions.reocr' })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'bookActions.rescan' })).not.toBeInTheDocument()
  })

  // A book OCR gave up on is parked as processed, so it can be tried again.
  it('offers re-OCR on a book OCR gave up on', () => {
    renderMenu({ index_error: 'ocr-failed', indexed: true, can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.getByRole('menuitem', { name: 'bookActions.reocr' })).toBeInTheDocument()
  })

  it('re-OCR reveals a DPI field and posts to /reindex', async () => {
    renderMenu({ id: 'b4', index_error: 'image-only', can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.reocr' }))
    fireEvent.click(screen.getByText('reocr.run'))
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/books/b4/reindex'))
  })

  it('re-OCR posts the entered DPI as a query param', async () => {
    renderMenu({ id: 'b5', index_error: 'ocr', can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.reocr' }))
    fireEvent.change(screen.getByLabelText('reocr.dpiLabel'), { target: { value: '300' } })
    fireEvent.click(screen.getByText('reocr.run'))
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/books/b5/reindex?ocr_dpi=300'))
  })

  it('re-OCR runs from the keyboard alone: unfold, type a DPI, press Enter', async () => {
    const user = userEvent.setup()
    renderMenu({ id: 'b6', index_error: 'ocr', can_reocr: true })
    screen.getByLabelText('a11y.bookActions').focus()
    await user.keyboard('{Enter}')
    const reocr = screen.getByRole('menuitem', { name: 'bookActions.reocr' })
    while (document.activeElement !== reocr) await user.keyboard('{ArrowDown}')
    await user.keyboard('{Enter}')
    const field = screen.getByLabelText('reocr.dpiLabel')
    await waitFor(() => expect(field).toHaveFocus())
    await user.keyboard('300{Enter}')
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/books/b6/reindex?ocr_dpi=300'))
  })

  it('re-OCR lets Tab reach the run button inside the unfolded field', async () => {
    const user = userEvent.setup()
    renderMenu({ id: 'b7', index_error: 'ocr', can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.reocr' }))
    await waitFor(() => expect(screen.getByLabelText('reocr.dpiLabel')).toHaveFocus())
    await user.keyboard('{Tab}')
    expect(screen.getByRole('button', { name: 'reocr.run' })).toHaveFocus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/books/b7/reindex'))
  })

  it('seeds the DPI field from an existing per-book override', () => {
    renderMenu({ index_error: 'ocr', can_reocr: true, ocr_dpi: 250 })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.reocr' }))
    expect(screen.getByLabelText('reocr.dpiLabel')).toHaveValue(250)
  })

  it('shows re-OCR for a thin-text scan the server marks can_reocr', () => {
    // A scan with a few text pages has its own text layer (index_error ''),
    // but too little of it for the book to be searchable: Re-OCR still applies.
    renderMenu({ index_error: '', can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.getByRole('menuitem', { name: 'bookActions.reocr' })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'bookActions.rescan' })).not.toBeInTheDocument()
  })

  it('hides re-OCR when the server says it does not apply, whatever index_error says', () => {
    renderMenu({ index_error: 'ocr', can_reocr: false })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.reocr' })).not.toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'bookActions.rescan' })).toBeInTheDocument()
  })

  it('shows the re-OCR error when the reindex request fails', async () => {
    mockPost.mockRejectedValueOnce(new Error('boom'))
    renderMenu({ id: 'b6', can_reocr: true })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'bookActions.reocr' }))
    fireEvent.click(screen.getByText('reocr.run'))
    expect(await screen.findByText('reocr.error')).toBeInTheDocument()
  })

  // --- permissions / type gating ---

  it('hides re-index items when onEdit is not provided (non-editor)', () => {
    render(<BookActionsMenu book={makeBook({ index_error: '' })} />)
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.rescan' })).not.toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'bookActions.reocr' })).not.toBeInTheDocument()
    // download is still available to everyone
    expect(screen.getByRole('menuitem', { name: 'bookActions.download' })).toBeInTheDocument()
  })

  it('hides re-index items for non-PDF books', () => {
    renderMenu({ mime_type: 'application/zip' })
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menuitem', { name: 'bookActions.rescan' })).not.toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'bookActions.reocr' })).not.toBeInTheDocument()
  })

  it('marks the trigger active when the book is being edited', () => {
    renderMenu({}, { editing: true })
    const trigger = screen.getByLabelText('a11y.bookActions')
    expect(trigger.style.color).toBe('var(--gold)')
  })

  describe('file actions', () => {
    const withFile = { relative_path: 'books/System/core/tome.pdf', filename: 'tome.pdf' }

    it('offers move, rename and delete to an admin on a writable library', () => {
      mockRole = 'admin'
      mockLibraryWritable = true
      renderMenu(withFile)
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))

      expect(screen.getByTestId('book-move-file')).toBeInTheDocument()
      expect(screen.getByTestId('book-rename-file')).toBeInTheDocument()
      expect(screen.getByTestId('book-delete-file')).toBeInTheDocument()
    })

    it('groups them last, behind a divider', () => {
      mockRole = 'admin'
      mockLibraryWritable = true
      renderMenu(withFile)
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))

      // They act on the bytes rather than the record, and one cannot be undone,
      // so they must stay separated from the routine items above.
      const menu = screen.getByRole('menu')
      expect(menu.querySelector('[role="separator"]')).toBeInTheDocument()
      const items = [...menu.querySelectorAll<HTMLElement>('[role="menuitem"]')]
      expect(items.slice(-3).map((el) => el.dataset.testid)).toEqual([
        'book-move-file',
        'book-rename-file',
        'book-delete-file',
      ])
    })

    it('hides move and rename on a read-only library, but keeps remove', () => {
      // Remove survives because its default writes nothing to disk: it drops the
      // record and leaves the file. On a read-only mount that is the only
      // cleanup still possible, so hiding it would remove the one usable action.
      mockRole = 'admin'
      mockLibraryWritable = false
      renderMenu(withFile)
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))

      expect(screen.queryByTestId('book-move-file')).not.toBeInTheDocument()
      expect(screen.queryByTestId('book-rename-file')).not.toBeInTheDocument()
      expect(screen.getByTestId('book-delete-file')).toBeInTheDocument()
    })

    it('hides them from a gm', () => {
      mockRole = 'gm'
      mockLibraryWritable = true
      renderMenu(withFile)
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))

      expect(screen.queryByTestId('book-move-file')).not.toBeInTheDocument()
    })

    it('hides them for a book whose path is unknown', () => {
      mockRole = 'admin'
      mockLibraryWritable = true
      renderMenu()
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))

      // Nothing to act on without a path, so the group is not offered.
      expect(screen.queryByTestId('book-move-file')).not.toBeInTheDocument()
    })

    it('opens the delete confirmation', async () => {
      mockRole = 'admin'
      mockLibraryWritable = true
      renderMenu(withFile)
      fireEvent.click(screen.getByLabelText('a11y.bookActions'))
      fireEvent.click(screen.getByTestId('book-delete-file'))

      // Deleting is never one click: the dialog is the guard.
      expect(await screen.findByRole('dialog')).toBeInTheDocument()
    })
  })
})

// VariantMenuItems (the pre-existing "switch version" rows) calls useNavigate,
// so this group renders inside a Router; the base renderMenu above does not.
const renderVersionMenu = (book: Record<string, unknown>) =>
  render(
    <MemoryRouter>
      <BookActionsMenu book={makeBook(book)} onEdit={() => {}} />
    </MemoryRouter>
  )

// Issue #487: right-clicking the book opens the same menu the kebab does. The
// kebab is kept; this is a second way in.
describe('BookActionsMenu right-click', () => {
  function Row(props: Record<string, unknown>) {
    const ref = useRef<HTMLDivElement>(null)
    return (
      <div ref={ref} data-testid="row">
        <span>Player's Handbook</span>
        <BookActionsMenu book={makeBook()} onEdit={() => {}} contextTarget={ref} {...props} />
      </div>
    )
  }

  beforeEach(() => {
    mockCampaignList.mockResolvedValue([])
    mockHideCampaigns = false
    mockGetBookPrefs.mockReturnValue({})
  })

  it('opens the menu in place of the browser menu', () => {
    render(<Row />)
    // fireEvent returns false when the default (the native menu) was prevented.
    expect(fireEvent.contextMenu(screen.getByText("Player's Handbook"))).toBe(false)
    expect(screen.getByRole('menuitem', { name: 'bookActions.edit' })).toBeInTheDocument()
  })

  it('offers the same items as the kebab', () => {
    render(<Row />)
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    const fromKebab = screen.getAllByRole('menuitem').map((el) => el.textContent)
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()

    fireEvent.contextMenu(screen.getByTestId('row'))
    expect(screen.getAllByRole('menuitem').map((el) => el.textContent)).toEqual(fromKebab)
  })

  it('leaves shift+right-click to the browser', () => {
    render(<Row />)
    expect(fireEvent.contextMenu(screen.getByTestId('row'), { shiftKey: true })).toBe(true)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('closes on a click outside, like the kebab menu', () => {
    render(<Row />)
    fireEvent.contextMenu(screen.getByTestId('row'))
    expect(screen.getByRole('menu')).toBeInTheDocument()
    fireEvent.mouseDown(document.body)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('is closed by the kebab when it is already open', () => {
    render(<Row />)
    fireEvent.contextMenu(screen.getByTestId('row'))
    fireEvent.click(screen.getByLabelText('a11y.bookActions'))
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('does not hijack right-clicks inside the menu', () => {
    // The menu is portalled out of the row, so it is not the row's DOM child
    // even though React bubbles its events through the row.
    render(<Row />)
    fireEvent.contextMenu(screen.getByTestId('row'))
    expect(fireEvent.contextMenu(screen.getByRole('menu'))).toBe(true)
  })

  it('does not hijack right-clicks inside a modal the menu opened', async () => {
    // A text field in the campaign picker should keep the browser's
    // cut / copy / paste menu.
    render(<Row />)
    fireEvent.contextMenu(screen.getByTestId('row'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'resources.addToCampaign' }))
    const dialog = await screen.findByRole('dialog')
    expect(fireEvent.contextMenu(dialog)).toBe(true)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('does nothing without a context target', () => {
    const { container } = render(
      <div>
        <BookActionsMenu book={makeBook()} onEdit={() => {}} />
      </div>
    )
    expect(fireEvent.contextMenu(container.firstChild!)).toBe(true)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })
})

describe('BookActionsMenu version actions', () => {
  beforeEach(() => {
    mockGet.mockClear()
    mockGet.mockResolvedValue({
      id: 'b1',
      variant_main_id: 'b1',
      variants: [{ id: 'b2', kind: 'printer-friendly', label: '' }],
    })
  })

  it('offers a plain download for a book with one version', () => {
    renderVersionMenu({ variant_count: 0 })
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByRole('menuitem', { name: 'bookActions.download' })).toHaveAttribute(
      'href',
      'http://localhost/books/b1/file'
    )
    expect(
      screen.queryByRole('menuitem', { name: 'variants.downloadVersion' })
    ).not.toBeInTheDocument()
  })

  it('offers both switch-version and download-version for a book with two', () => {
    renderVersionMenu({ variant_count: 1 })
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByRole('menuitem', { name: 'variants.switchLabel' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'variants.downloadVersion' })).toBeInTheDocument()
    // The single-version download row is replaced, not duplicated.
    expect(screen.queryByRole('menuitem', { name: 'bookActions.download' })).not.toBeInTheDocument()
  })

  it('lists a download link per version once expanded', async () => {
    renderVersionMenu({ variant_count: 1 })
    fireEvent.click(screen.getByRole('button'))
    fireEvent.click(screen.getByRole('menuitem', { name: 'variants.downloadVersion' }))
    await waitFor(() =>
      expect(screen.getByRole('menuitem', { name: 'variants.mainVersion' })).toHaveAttribute(
        'href',
        'http://localhost/books/b1/file'
      )
    )
    expect(
      screen.getByRole('menuitem', { name: 'variants.kind.printer-friendly' })
    ).toHaveAttribute('href', 'http://localhost/books/b2/file')
  })
})
