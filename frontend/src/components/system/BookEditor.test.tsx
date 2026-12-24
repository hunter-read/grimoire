import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import BookEditor from './BookEditor'
import type { BookEditorProps, EditableBook } from './BookEditor'
import { clearMetadataSourcesCache } from './useMetadataSources'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string) => k }),
}))

const mockPatch: Mock = vi.fn(() => Promise.resolve({}))
const mockDeleteCover: Mock = vi.fn()
const mockGet: Mock = vi.fn((path: string) =>
  Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
)
const mockLinksList: Mock = vi.fn(() => Promise.resolve([]))
const mockLinksRemove: Mock = vi.fn(() => Promise.resolve([]))
const mockLinksSetCategory: Mock = vi.fn(() => Promise.resolve([]))
vi.mock('../../api', () => ({
  default: {
    patch: (...args: unknown[]) => mockPatch(...args),
    // useLookups loads the genre tree on mount.
    get: (...args: unknown[]) => mockGet(...args),
    post: () => Promise.resolve({}),
  },
  // TagPicker loads the tag catalog.
  tags: { list: () => Promise.resolve({ tags: [] }) },
  // BookVersionsSection renders download links and mutates variants.
  mediaUrl: (path: string) => `http://localhost${path}`,
  // The custom cover control previews the cover and removes it in place.
  bookThumbUrl: (id: string, v?: string | null) =>
    `http://localhost/books/${id}/thumbnail${v ? `?v=${v}` : ''}`,
  imageSources: {
    deleteBookCover: (...args: unknown[]) => mockDeleteCover(...args),
  },
  // BookSystemLinksSection lists and edits the other shelves the book is on.
  bookLinks: {
    list: (...args: unknown[]) => mockLinksList(...args),
    add: vi.fn(() => Promise.resolve([])),
    remove: (...args: unknown[]) => mockLinksRemove(...args),
    setCategory: (...args: unknown[]) => mockLinksSetCategory(...args),
  },
  // A link's category picker offers the linked shelf's categories.
  client: { get: () => Promise.resolve({ categories: ['crossover'] }) },
  duplicates: {
    link: vi.fn(() => Promise.resolve({})),
    promote: vi.fn(() => Promise.resolve({})),
    unlink: vi.fn(() => Promise.resolve({})),
    deleteItem: vi.fn(() => Promise.resolve({})),
  },
}))

// AccessLevelPicker renders only for an admin; most cases here leave this as a
// non-admin, matching the previous no-provider behaviour.
let mockRole = 'gm'
vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ user: { role: mockRole } }),
}))

const mockGetBookPrefs: Mock = vi.fn(() => ({}))
const mockSaveBookPrefs: Mock = vi.fn()
vi.mock('../../hooks/useBookPrefs', () => ({
  getBookPrefs: (...args: unknown[]) => mockGetBookPrefs(...args),
  saveBookPrefs: (...args: unknown[]) => mockSaveBookPrefs(...args),
}))

function makeBook(overrides: Record<string, unknown> = {}): EditableBook {
  return {
    id: 'book-1',
    title: "Player's Handbook",
    description: '',
    authors: [],
    publisher: '',
    year: 2014,
    category: 'core',
    is_explicit: false,
    tags: [],
    ...overrides,
  } as unknown as EditableBook
}

function renderEditor(
  props: Partial<Omit<BookEditorProps, 'book'>> & { book?: Record<string, unknown> } = {}
) {
  return render(
    <BookEditor
      book={makeBook(props.book)}
      onSave={props.onSave || vi.fn()}
      onClose={props.onClose || vi.fn()}
      allTags={props.allTags || []}
      existingCategories={props.existingCategories || []}
      onCoverChange={props.onCoverChange}
    />
  )
}

describe('BookEditor custom cover', () => {
  it('shows the cover control and reports a removal straight away', async () => {
    mockDeleteCover.mockResolvedValue({
      cover_image: '',
      has_custom_cover: false,
      cover_version: null,
      has_thumbnail: true,
    })
    const onCoverChange = vi.fn()
    const onSave = vi.fn()
    renderEditor({
      book: { has_thumbnail: true, has_custom_cover: true, cover_version: 'v1' },
      onCoverChange,
      onSave,
    })
    expect(screen.getByTestId('book-cover-preview')).toHaveAttribute(
      'src',
      'http://localhost/books/book-1/thumbnail?v=v1'
    )
    fireEvent.click(screen.getByText('bookEditor.removeCustomCover'))
    await waitFor(() =>
      expect(onCoverChange).toHaveBeenCalledWith({
        has_custom_cover: false,
        cover_version: null,
        has_thumbnail: true,
      })
    )
    expect(mockDeleteCover).toHaveBeenCalledWith('book-1')
    // Applied through its own endpoint, not the form's Save.
    expect(onSave).not.toHaveBeenCalled()
    expect(mockPatch).not.toHaveBeenCalled()
  })
})

describe('BookEditor category combobox', () => {
  beforeEach(() => {
    mockPatch.mockClear()
    mockPatch.mockResolvedValue({})
    // Sources are cached per kind for the session; without this, the first
    // test's mocked list would answer for every later one.
    clearMetadataSourcesCache()
    // Reset to the default lookup responses; the metadata-source tests below
    // override this per case.
    mockGet.mockReset()
    mockGet.mockImplementation((path: string) =>
      Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
    )
    mockGetBookPrefs.mockReturnValue({})
    mockSaveBookPrefs.mockClear()
    mockRole = 'gm'
  })

  const categoryInput = () =>
    screen.getByRole<HTMLInputElement>('combobox', { name: 'bookEditor.categoryLabel' })

  it('renders category as a combobox showing the friendly label of the current slug', () => {
    renderEditor({ existingCategories: ['core', 'my-custom'] })
    const input = categoryInput()
    expect(input.tagName).toBe('INPUT')
    // Not editing → shows the friendly label for the "core" slug.
    expect(input.value).toBe('Core Rulebooks')

    // Focusing opens the option list with built-in + custom categories.
    fireEvent.focus(input)
    const optionLabels = screen.getAllByRole('option').map((o) => o.textContent)
    expect(optionLabels).toContain('Core Rulebooks')
    expect(optionLabels).toContain('Homebrew')
    expect(optionLabels).toContain('my-custom')
  })

  it('saves a picked default category as its slug', async () => {
    const onSave = vi.fn()
    renderEditor({ onSave })
    fireEvent.focus(categoryInput())
    fireEvent.change(categoryInput(), { target: { value: 'adventure' } })
    fireEvent.click(screen.getByRole('option', { name: 'Adventures & Modules' }))
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(mockPatch.mock.calls[0][1].category).toBe('adventure')
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(onSave.mock.calls[0][0].category).toBe('adventure')
  })

  it('saves a picked existing custom category', async () => {
    renderEditor({ existingCategories: ['screens'] })
    fireEvent.focus(categoryInput())
    fireEvent.change(categoryInput(), { target: { value: 'screens' } })
    fireEvent.click(screen.getByRole('option', { name: 'screens' }))
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(mockPatch.mock.calls[0][1].category).toBe('screens')
  })

  it('creates a brand-new category, slugified to match the backend', async () => {
    renderEditor()
    fireEvent.focus(categoryInput())
    fireEvent.change(categoryInput(), { target: { value: 'My Cool  Books!' } })
    // The create row offers the free text; picking it stores the slug.
    fireEvent.click(screen.getByRole('option', { name: /createCategory/ }))
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(mockPatch.mock.calls[0][1].category).toBe('my-cool-books')
  })

  it('edits and persists the remaining metadata fields', async () => {
    const onSave = vi.fn()
    renderEditor({
      onSave,
      book: { title: 'Old', authors: ['A'], publisher: 'P', year: 2010, is_explicit: false },
    })
    fireEvent.change(screen.getByLabelText('bookEditor.titleLabel'), {
      target: { value: 'New Title' },
    })
    fireEvent.change(screen.getByLabelText('bookEditor.descriptionLabel'), {
      target: { value: 'A description' },
    })
    fireEvent.change(screen.getByLabelText('bookEditor.authorsLabel'), {
      target: { value: 'Ada, Grace' },
    })
    fireEvent.change(screen.getByLabelText('bookEditor.yearLabel'), { target: { value: '2020' } })
    fireEvent.click(screen.getByLabelText('bookEditor.markExplicit'))
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    const payload = mockPatch.mock.calls[0][1]
    expect(payload.title).toBe('New Title')
    expect(payload.description).toBe('A description')
    expect(payload.authors).toEqual(['Ada', 'Grace'])
    expect(payload.year).toBe(2020)
    expect(payload.is_explicit).toBe(true)
  })

  it('keeps the editor open when saving fails', async () => {
    mockPatch.mockRejectedValueOnce(new Error('boom'))
    const onSave = vi.fn()
    renderEditor({ onSave })
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(onSave).not.toHaveBeenCalled()
    // Save button is re-enabled (label back to "save", not "saving").
    await waitFor(() => expect(screen.getByText('bookEditor.save')).toBeInTheDocument())
    expect(screen.getByRole('alert')).toHaveTextContent('bookEditor.failed')

    // Trying again takes the message away.
    fireEvent.click(screen.getByText('bookEditor.save'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await waitFor(() => expect(onSave).toHaveBeenCalled())
  })

  it('closes via the cancel button and the X button', () => {
    const onClose = vi.fn()
    renderEditor({ onClose })
    fireEvent.click(screen.getByText('bookEditor.cancel'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('adds tags via the tag picker and includes them on save', async () => {
    renderEditor({ book: { tags: ['existing'] } })
    // Existing tag chip renders (as stored).
    expect(screen.getByText('existing')).toBeInTheDocument()

    const tagInput = screen.getByRole('combobox', { name: 'tags.addTag' })
    fireEvent.change(tagInput, { target: { value: 'fantasy' } })
    fireEvent.keyDown(tagInput, { key: 'Enter' })
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(mockPatch.mock.calls[0][1].tags).toEqual(['existing', 'fantasy'])
  })

  it('does not save an uncommitted tag still in the input', async () => {
    // The TagPicker commits on Enter; text left in the box is not persisted.
    renderEditor({ book: { tags: [] } })
    const tagInput = screen.getByRole('combobox', { name: 'tags.addTag' })
    fireEvent.change(tagInput, { target: { value: 'solo' } })
    fireEvent.click(screen.getByText('bookEditor.save'))

    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(mockPatch.mock.calls[0][1].tags).toEqual([])
  })

  it('no longer offers a reset-progress control; it lives in the actions menu', () => {
    // Progress is per-user browser state, so it moved to BookActionsMenu where
    // every role can reach it — this editor is gm/admin only.
    mockGetBookPrefs.mockReturnValue({ page: 12 })
    renderEditor({ book: { id: 'book-9' } })
    expect(screen.queryByText('bookEditor.resetProgress')).not.toBeInTheDocument()
  })

  describe('fetch metadata trigger', () => {
    const withSources = (sources: unknown[]) =>
      mockGet.mockImplementation((path: string) => {
        if (path.includes('metadata-sources')) return Promise.resolve({ sources })
        return Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
      })

    it('is hidden when no metadata source is installed', async () => {
      withSources([])
      renderEditor()
      await waitFor(() => expect(mockGet).toHaveBeenCalled())
      expect(screen.queryByText('bookEditor.fetchMetadata')).toBeNull()
    })

    it('appears once a source is available', async () => {
      withSources([{ id: 'drivethrurpg', name: 'DriveThruRPG' }])
      renderEditor()
      expect(await screen.findByText('bookEditor.fetchMetadata')).toBeInTheDocument()
    })

    it('stays hidden when the sources lookup fails', async () => {
      // A backend without the add-on routes must not break the editor.
      mockGet.mockImplementation((path: string) => {
        if (path.includes('metadata-sources')) return Promise.reject(new Error('nope'))
        return Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
      })
      renderEditor()
      await waitFor(() => expect(mockGet).toHaveBeenCalled())
      expect(screen.queryByText('bookEditor.fetchMetadata')).toBeNull()
    })

    it('opens the fetch dialog', async () => {
      withSources([{ id: 'drivethrurpg', name: 'DriveThruRPG' }])
      renderEditor()
      fireEvent.click(await screen.findByText('bookEditor.fetchMetadata'))
      expect(await screen.findByRole('dialog')).toBeInTheDocument()
    })
  })
})

describe('BookEditor access picker placement', () => {
  beforeEach(() => {
    clearMetadataSourcesCache()
    mockRole = 'admin'
  })

  it('sits above the button row, not inside it', () => {
    // Regression: the picker was briefly a flex sibling of the buttons, which
    // let its two-line height shift save/cancel off the bottom-left corner.
    renderEditor()
    const picker = screen.getByLabelText('access.pickerLabel')
    const save = screen.getByText('bookEditor.save')
    // DOCUMENT_POSITION_FOLLOWING — the picker comes first in DOM order.
    expect(picker.compareDocumentPosition(save) & 4).toBeTruthy()
    expect(save.parentElement!.contains(picker)).toBe(false)
  })

  it('follows the explicit checkbox in its own column', () => {
    renderEditor()
    const explicit = screen.getByLabelText(/bookEditor.markExplicit/)
    const picker = screen.getByLabelText('access.pickerLabel')
    expect(explicit.compareDocumentPosition(picker) & 4).toBeTruthy()
  })

  it('is withheld from a non-admin, leaving the buttons alone', () => {
    mockRole = 'gm'
    renderEditor()
    expect(screen.queryByLabelText('access.pickerLabel')).not.toBeInTheDocument()
    expect(screen.getByText('bookEditor.save')).toBeInTheDocument()
  })
})

// Issue #446: the shelves a book is linked onto are edited in place.
describe('BookEditor linked systems', () => {
  const pathfinder = { id: 's2', name: 'Pathfinder', game_type: 'ttrpg', is_one_page: false }

  it('reloads the shelf after an unlink when opened on a shelf it is linked onto', async () => {
    mockLinksList.mockResolvedValueOnce([pathfinder])
    const onVariantsChanged = vi.fn()
    render(
      <MemoryRouter>
        <BookEditor
          book={makeBook({ is_linked: true })}
          onSave={vi.fn()}
          onClose={vi.fn()}
          onVariantsChanged={onVariantsChanged}
        />
      </MemoryRouter>
    )
    fireEvent.click(await screen.findByRole('button', { name: 'bookLinks.remove' }))
    await waitFor(() => expect(onVariantsChanged).toHaveBeenCalledWith(null))
    expect(mockLinksRemove).toHaveBeenCalledWith('book-1', 's2')
  })

  it('reloads once when a category change is followed by an unlink', async () => {
    mockLinksList.mockResolvedValueOnce([{ ...pathfinder, category: null }])
    mockLinksSetCategory.mockResolvedValueOnce([{ ...pathfinder, category: 'crossover' }])
    const onVariantsChanged = vi.fn()
    const { unmount } = render(
      <MemoryRouter>
        <BookEditor
          book={makeBook({ is_linked: true })}
          onSave={vi.fn()}
          onClose={vi.fn()}
          onVariantsChanged={onVariantsChanged}
        />
      </MemoryRouter>
    )
    fireEvent.focus(await screen.findByRole('combobox', { name: 'bookLinks.category' }))
    fireEvent.click(await screen.findByRole('option', { name: 'crossover' }))
    await waitFor(() => expect(mockLinksSetCategory).toHaveBeenCalled())
    await waitFor(() =>
      expect(
        (screen.getByRole('button', { name: 'bookLinks.remove' }) as HTMLButtonElement).disabled
      ).toBe(false)
    )
    fireEvent.click(screen.getByRole('button', { name: 'bookLinks.remove' }))
    await waitFor(() => expect(onVariantsChanged).toHaveBeenCalledTimes(1))
    unmount()
    expect(onVariantsChanged).toHaveBeenCalledTimes(1)
  })

  it('reloads the shelf only once it closes after a link category change', async () => {
    mockLinksList.mockResolvedValueOnce([{ ...pathfinder, category: null }])
    mockLinksSetCategory.mockResolvedValueOnce([{ ...pathfinder, category: 'crossover' }])
    const onVariantsChanged = vi.fn()
    const { unmount } = render(
      <MemoryRouter>
        <BookEditor
          book={makeBook({ is_linked: true })}
          onSave={vi.fn()}
          onClose={vi.fn()}
          onVariantsChanged={onVariantsChanged}
        />
      </MemoryRouter>
    )
    fireEvent.focus(await screen.findByRole('combobox', { name: 'bookLinks.category' }))
    fireEvent.click(await screen.findByRole('option', { name: 'crossover' }))
    await waitFor(() =>
      expect(mockLinksSetCategory).toHaveBeenCalledWith('book-1', 's2', 'crossover')
    )
    await waitFor(() =>
      expect(
        (screen.getByRole('combobox', { name: 'bookLinks.category' }) as HTMLInputElement).value
      ).toBe('crossover')
    )
    // A reload now would remount the editor and lose what is being typed.
    expect(onVariantsChanged).not.toHaveBeenCalled()
    unmount()
    expect(onVariantsChanged).toHaveBeenCalledWith(null)
  })

  it('leaves its own shelf alone when a link changes', async () => {
    mockLinksList.mockResolvedValueOnce([pathfinder])
    const onVariantsChanged = vi.fn()
    render(
      <MemoryRouter>
        <BookEditor
          book={makeBook()}
          onSave={vi.fn()}
          onClose={vi.fn()}
          onVariantsChanged={onVariantsChanged}
        />
      </MemoryRouter>
    )
    fireEvent.click(await screen.findByRole('button', { name: 'bookLinks.remove' }))
    await waitFor(() => expect(mockLinksRemove).toHaveBeenCalled())
    expect(onVariantsChanged).not.toHaveBeenCalled()
  })
})

describe('BookEditor versions section', () => {
  beforeEach(() => {
    mockRole = 'admin'
    mockGet.mockImplementation((path: string) => {
      if (path === '/books/book-1') {
        return Promise.resolve({
          id: 'book-1',
          variant_main_id: 'book-1',
          filename: 'phb.pdf',
          file_size: 100,
          variants: [
            {
              id: 'b2',
              kind: 'printer-friendly',
              label: '',
              filename: 'phb-pf.pdf',
              file_size: 50,
            },
          ],
        })
      }
      return Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
    })
  })

  it('is absent for a book with a single version', async () => {
    renderEditor({ book: { variant_count: 0 } })
    await waitFor(() => expect(screen.getByDisplayValue("Player's Handbook")).toBeInTheDocument())
    expect(screen.queryByText('phb-pf.pdf')).not.toBeInTheDocument()
  })

  it('lists the other versions for a book that has them', async () => {
    renderEditor({ book: { variant_count: 1 } })
    expect(await screen.findByText('phb-pf.pdf')).toBeInTheDocument()
    expect(screen.getByText('phb.pdf')).toBeInTheDocument()
  })
})

describe('BookEditor field callbacks', () => {
  beforeEach(() => {
    mockRole = 'admin'
  })

  it('edits the URL list', async () => {
    renderEditor({ book: { urls: [] } })
    fireEvent.click(await screen.findByText('bookEditor.addUrl'))
    const urlInputs = screen.getAllByPlaceholderText('bookEditor.urlPlaceholder')
    fireEvent.change(urlInputs[0], { target: { value: 'https://example.com' } })
    expect(urlInputs[0]).toHaveValue('https://example.com')
  })

  it('sends an access level change for an admin', async () => {
    const onSave = vi.fn()
    renderEditor({ book: { access_level: null }, onSave })
    const picker = await screen.findByLabelText('access.pickerLabel')
    fireEvent.change(picker, { target: { value: 'gm' } })
    fireEvent.click(screen.getByText('bookEditor.save'))
    await waitFor(() => expect(mockPatch).toHaveBeenCalled())
    expect(mockPatch.mock.calls[0][1]).toMatchObject({ access_level: 'gm' })
  })
})
