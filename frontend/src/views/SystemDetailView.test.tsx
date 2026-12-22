import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import SystemDetailView from './SystemDetailView'
import api, { bulk, tags as tagsApi } from '../api'
import { fakeShelfGet } from '../test/fakeBrowseApi'

type Fixture = Record<string, unknown>
type Book = Fixture & { id: string }

const mockGet = vi.mocked(api.get) as unknown as Mock
const mockPatch = vi.mocked(api.patch) as unknown as Mock
const mockUpload = vi.mocked(api.upload) as unknown as Mock

// ── Mocks ────────────────────────────────────────────────────────────────────

vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    patch: vi.fn(() => Promise.resolve({})),
    post: vi.fn(() => Promise.resolve({})),
    delete: vi.fn(() => Promise.resolve({})),
    upload: vi.fn(() => Promise.resolve({})),
  },
  bulk: {
    addTags: vi.fn(() => Promise.resolve({ updated: [], errors: [], tags: {} })),
    update: vi.fn(() => Promise.resolve({ updated: [], errors: [] })),
    setFolderTags: vi.fn(() => Promise.resolve({ folders: [] })),
  },
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
  // The compendium's links (issue #835): nothing linked unless a test says so.
  compendium: {
    get: vi.fn(() =>
      Promise.resolve({ system_id: 's', packs: [], sheets: [], content_types: [], can_edit: true })
    ),
    setLinks: vi.fn(() => Promise.resolve({})),
  },
  content: { packs: vi.fn(() => Promise.resolve({ packs: [] })) },
  characters: { listSchemas: vi.fn(() => Promise.resolve({ schemas: [] })) },
  mediaUrl: (path: string) => `http://localhost${path}`,
  // The cover is set through the shared image picker (issue #286).
  imageSources: {
    setSystemCover: vi.fn(() => Promise.resolve({ cover_image: 'system-1.webp' })),
    search: vi.fn(() => Promise.resolve([])),
    thumbUrl: (type: string, id: string) => `http://localhost/api/${type}s/${id}/thumbnail`,
  },
}))

// Open the shared filter modal (favourites/tags/genres live there now).
const openBookFilters = () => userEvent.click(screen.getByRole('button', { name: 'Filters' }))

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...actual,
    useParams: () => ({ systemId: 'system-1' }),
    useNavigate: () => mockNavigate,
  }
})

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', role: 'admin' } }),
}))

const mockIsFavorite = vi.fn<(type: string, id: string) => boolean>(() => false)
vi.mock('../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: mockIsFavorite, toggleFavorite: vi.fn() }),
}))

vi.mock('../components/FavoriteButton', () => ({
  default: () => null,
}))

vi.mock('../components/DownloadArchiveModal', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div data-testid="download-modal">
      <button onClick={onClose}>Close</button>
    </div>
  ),
}))

const bookEditorProps = vi.fn()
vi.mock('../components/system/BookEditor', () => ({
  default: (props: { onClose: () => void }) => {
    bookEditorProps(props)
    return (
      <div data-testid="book-editor">
        <button onClick={props.onClose}>Close Editor</button>
      </div>
    )
  },
}))

vi.mock('../components/system/SystemEditor', () => ({
  default: () => <div data-testid="system-editor" />,
}))

// Bulk-selection surfaces: expose minimal buttons that fire the callbacks the
// view wires up, so the bulk handlers (applyBulkTags / applyBookEdits) run.
vi.mock('../components/BulkActionBar', () => ({
  default: ({
    count,
    applying,
    onApplyTags,
    onBulkEdit,
  }: {
    count: number
    applying: boolean
    onApplyTags: (tags: string[]) => void
    onBulkEdit: () => void
  }) => (
    <div data-testid="bulk-bar">
      <span data-testid="bulk-count">{count}</span>
      <span data-testid="bulk-applying">{String(applying)}</span>
      <button onClick={() => onApplyTags(['fresh'])}>bulk-apply-tags</button>
      <button onClick={onBulkEdit}>bulk-edit</button>
    </div>
  ),
}))

vi.mock('../components/BulkEditModal', () => ({
  default: ({
    items,
    onSaved,
  }: {
    items: { id: string }[]
    onSaved: (edited: Record<string, unknown>) => void
  }) => (
    <div data-testid="bulk-edit-modal">
      <button onClick={() => onSaved(Object.fromEntries(items.map((b) => [b.id, { year: 1999 }])))}>
        bulk-save
      </button>
    </div>
  ),
}))

vi.mock('../components/AddToCampaignModal', () => ({
  default: () => <div data-testid="add-to-campaign" />,
}))

// Expose the rescan scope so tests can assert which folder a rescan targets.
vi.mock('../components/RescanButton', () => ({
  default: ({ scope }: { scope?: string }) => <div data-testid="rescan" data-scope={scope ?? ''} />,
}))

// ── Fixtures ─────────────────────────────────────────────────────────────────

function makeBook(overrides: Fixture = {}): Book {
  const id = (overrides.id as string | undefined) ?? `book-${Math.random().toString(36).slice(2)}`
  return {
    id,
    title: 'Test Book',
    category: 'core',
    page_count: 100,
    year: 2020,
    publisher: 'Publisher',
    has_thumbnail: false,
    is_explicit: false,
    is_missing: false,
    indexed: false,
    index_failed: false,
    index_error: '',
    tags: [],
    relative_path: `books/TestSystem/core/book.pdf`,
    ...overrides,
  }
}

function makeSystem(books: Book[] = []): Fixture & { books: Book[] } {
  return {
    id: 'system-1',
    name: 'Test System',
    slug: 'test-system',
    description: '',
    publishers: [],
    character_builder_url: '',
    tags: [],
    genre: '',
    cover_image: '',
    cover_book_id: null,
    is_explicit: false,
    books,
  }
}

// `restoreView` mimics arriving via the reader's back button, which is the only
// way persisted search/sort/filter state is restored; the default is a fresh
// navigation, which always starts clean.
// The shelf is fetched in pieces now (issue #221): the summary, the filter
// facets, the category/subfolder groups, and the books a page at a time. This
// serves all of them from one system object, its `books` included; any other
// URL (search, book folders, saved filters) falls through to `fallback`.
function serveSystem(
  system: Fixture & { books?: Book[] },
  fallback: (url: string) => Promise<unknown> = () => Promise.resolve({})
) {
  mockGet.mockImplementation(
    fakeShelfGet({
      system,
      books: system.books || [],
      isFavorite: (id: string) => mockIsFavorite('book', id),
      fallback,
    } as unknown as Parameters<typeof fakeShelfGet>[0])
  )
}

// Shows where the router is, so a test can follow a real link.
function LocationProbe() {
  const { pathname, state } = useLocation()
  return <div data-testid="location">{`${pathname}|${JSON.stringify(state)}`}</div>
}

function renderView({ restoreView = false, section = '/library' } = {}) {
  return render(
    <MemoryRouter
      initialEntries={[
        {
          pathname: `${section}/system/system-1`,
          state: restoreView ? { restoreView: true } : null,
        },
      ]}
    >
      <SystemDetailView />
      <LocationProbe />
    </MemoryRouter>
  )
}

// ── Tests ─────────────────────────────────────────────────────────────────────

describe('SystemDetailView — subfolder grouping', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockIsFavorite.mockReturnValue(false)
    // Session-persisted view state (grouping, collapse) must not leak between tests.
    sessionStorage.clear()
  })

  describe('getBookSubfolder logic (via render)', () => {
    it('renders a flat list when no books have subfolders', async () => {
      const books = [
        makeBook({ title: 'PHB', relative_path: 'books/TestSystem/core/phb.pdf' }),
        makeBook({ title: 'DMG', relative_path: 'books/TestSystem/core/dmg.pdf' }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
      expect(screen.getByText('DMG')).toBeInTheDocument()
      // No folder headers rendered — books show directly
      expect(screen.queryByRole('button', { name: /^monsters/i })).not.toBeInTheDocument()
    })

    it('renders BookFolderGroup headers when books have subfolders', async () => {
      const books = [
        makeBook({
          title: 'Bestiary 1',
          relative_path: 'books/TestSystem/core/monsters/Bestiary 1.pdf',
        }),
        makeBook({
          title: 'Bestiary 2',
          relative_path: 'books/TestSystem/core/monsters/Bestiary 2.pdf',
        }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() =>
        expect(screen.getByRole('button', { name: /^monsters/i })).toBeInTheDocument()
      )
    })

    it('books in a subfolder are grouped under one folder header', async () => {
      const books = [
        makeBook({ title: 'Bestiary 1', relative_path: 'books/TestSystem/core/monsters/b1.pdf' }),
        makeBook({ title: 'Bestiary 2', relative_path: 'books/TestSystem/core/monsters/b2.pdf' }),
        makeBook({ title: 'Bestiary 3', relative_path: 'books/TestSystem/core/monsters/b3.pdf' }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() => expect(screen.getByText('Bestiary 1')).toBeInTheDocument())
      expect(screen.getByText('Bestiary 2')).toBeInTheDocument()
      expect(screen.getByText('Bestiary 3')).toBeInTheDocument()
      // Only one "monsters" folder header
      expect(screen.getAllByRole('button', { name: /^monsters/i })).toHaveLength(1)
    })

    it('ungrouped books (no subfolder) render flat above folder groups', async () => {
      const books = [
        makeBook({ title: 'Core Rulebook', relative_path: 'books/TestSystem/core/crb.pdf' }),
        makeBook({
          title: 'Bestiary',
          relative_path: 'books/TestSystem/core/monsters/Bestiary.pdf',
        }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() => expect(screen.getByText('Core Rulebook')).toBeInTheDocument())
      expect(screen.getByText('Bestiary')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /^monsters/i })).toBeInTheDocument()
    })

    it('works for adventure category subfolders', async () => {
      const books = [
        makeBook({
          title: 'Ruins of Gauntlight',
          category: 'adventure',
          relative_path: 'books/TestSystem/adventures/Abomination Vaults/rog.pdf',
        }),
        makeBook({
          title: 'Strahd AP',
          category: 'adventure',
          relative_path: 'books/TestSystem/adventures/Curse of Strahd/cos.pdf',
        }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      // Each AP name should appear as a folder header button (aria-expanded)
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /^abomination vaults/i })).toBeInTheDocument()
      )
      expect(screen.getByRole('button', { name: /^curse of strahd/i })).toBeInTheDocument()
    })

    it('two different categories can each have subfolders independently', async () => {
      const books = [
        makeBook({
          title: 'Bestiary',
          category: 'core',
          relative_path: 'books/TestSystem/core/monsters/bestiary.pdf',
        }),
        makeBook({
          title: 'Adventure AP',
          category: 'adventure',
          relative_path: 'books/TestSystem/adventures/Big AP/ap.pdf',
        }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() =>
        expect(screen.getByRole('button', { name: /^monsters/i })).toBeInTheDocument()
      )
      expect(screen.getByRole('button', { name: /^big ap/i })).toBeInTheDocument()
    })

    it('subfolder collapse toggles visibility', async () => {
      const books = [
        makeBook({
          title: 'Bestiary',
          relative_path: 'books/TestSystem/core/monsters/bestiary.pdf',
        }),
      ]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() => expect(screen.getByText('Bestiary')).toBeInTheDocument())

      // Collapse the folder
      await userEvent.click(screen.getByRole('button', { name: /^monsters/i }))
      expect(screen.queryByText('Bestiary')).not.toBeInTheDocument()

      // Expand again
      await userEvent.click(screen.getByRole('button', { name: /^monsters/i }))
      expect(screen.getByText('Bestiary')).toBeInTheDocument()
    })
  })

  describe('book folder tagging', () => {
    // Return folder tags for the /book-folders endpoint, the system otherwise.
    function mockWithFolders(books: Book[], folders: Fixture[] = []) {
      serveSystem(makeSystem(books), (url: string) =>
        Promise.resolve(url.includes('/book-folders') ? { folders } : {})
      )
    }

    it('loads and shows existing book-folder tags on the folder header', async () => {
      const books = [
        makeBook({ title: 'Bestiary', relative_path: 'books/TestSystem/core/monsters/b.pdf' }),
      ]
      mockWithFolders(books, [{ path: 'system-1/core/monsters', tags: ['Gothic'] }])
      renderView()
      await waitFor(() => expect(screen.getByText('Bestiary')).toBeInTheDocument())
      expect(screen.getByText('Gothic')).toBeInTheDocument()
    })

    it('saves book-folder tags via PATCH with the full folder path', async () => {
      const books = [
        makeBook({ title: 'Bestiary', relative_path: 'books/TestSystem/core/monsters/b.pdf' }),
      ]
      mockWithFolders(books, [])
      renderView()
      await waitFor(() => expect(screen.getByText('Bestiary')).toBeInTheDocument())
      // Open the folder's tag editor; the InlineTagEditor commits on every add.
      await userEvent.click(screen.getByRole('button', { name: /add tags/i }))
      const input = await screen.findByRole('combobox', { name: /add tag/i })
      await userEvent.type(input, 'Gothic{Enter}')
      await waitFor(() =>
        expect(api.patch).toHaveBeenCalledWith('/systems/system-1/book-folders', {
          path: 'system-1/core/monsters',
          tags: ['Gothic'],
        })
      )
    })
  })

  describe('system header', () => {
    it('renders the system name', async () => {
      serveSystem(makeSystem())
      renderView()
      await waitFor(() => expect(screen.getByText('Test System')).toBeInTheDocument())
    })

    it('shows a spinner while loading', () => {
      mockGet.mockReturnValue(new Promise(() => {})) // never resolves
      renderView()
      expect(document.querySelector('svg')).toBeInTheDocument() // Spinner renders an SVG
    })

    it('says a missing system is gone, rather than spinning', async () => {
      mockGet.mockImplementation((url: string) =>
        url.startsWith('/systems/system-1?')
          ? Promise.reject(Object.assign(new Error('Not found'), { status: 404 }))
          : Promise.resolve({})
      )
      renderView()
      expect(await screen.findByRole('alert')).toHaveTextContent(/could not be found/i)
    })

    it('shows the system-metadata Edit button for a normal system', async () => {
      serveSystem(makeSystem())
      renderView()
      await waitFor(() => expect(screen.getByText('Test System')).toBeInTheDocument())
      expect(screen.getByRole('button', { name: /edit/i })).toBeInTheDocument()
    })

    it('prettifies the name and hides Edit for a one-page collection', async () => {
      serveSystem({
        ...makeSystem(),
        name: 'one-page-rpgs',
        is_one_page: true,
      })
      renderView()
      await waitFor(() => expect(screen.getByText('One Page RPGs')).toBeInTheDocument())
      expect(screen.queryByRole('button', { name: /edit/i })).not.toBeInTheDocument()
    })

    it('hides Edit for a system-agnostic collection', async () => {
      serveSystem({
        ...makeSystem(),
        name: 'system-agnostic',
        is_system_agnostic: true,
      })
      renderView()
      await waitFor(() => expect(screen.getByText('System Agnostic')).toBeInTheDocument())
      expect(screen.queryByRole('button', { name: /edit/i })).not.toBeInTheDocument()
    })
  })

  describe('category section collapse', () => {
    it('collapses a category section when its header is clicked', async () => {
      const books = [makeBook({ title: 'PHB', relative_path: 'books/TestSystem/core/phb.pdf' })]
      serveSystem(makeSystem(books))
      renderView()

      await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

      await userEvent.click(screen.getByRole('button', { name: /^core rulebooks/i }))
      expect(screen.queryByText('PHB')).not.toBeInTheDocument()
    })
  })

  describe('category grouping toggle', () => {
    it('flattens the book list (hides category headers) and keeps all books', async () => {
      const books = [
        makeBook({
          title: 'PHB',
          category: 'core',
          relative_path: 'books/TestSystem/core/phb.pdf',
        }),
        makeBook({
          title: 'Strahd',
          category: 'adventure',
          relative_path: 'books/TestSystem/adventure/cos.pdf',
        }),
      ]
      serveSystem(makeSystem(books))
      renderView()
      await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
      // Grouped by default: category headers exist, the switch is on.
      expect(screen.getByRole('button', { name: /^core rulebooks/i })).toBeInTheDocument()
      const groupSwitch = screen.getByRole('switch', { name: /group/i })
      expect(groupSwitch).toBeChecked()

      // Toggle to flat.
      await userEvent.click(groupSwitch)
      // Headers gone, but both books still shown.
      expect(screen.queryByRole('button', { name: /^core rulebooks/i })).not.toBeInTheDocument()
      expect(groupSwitch).not.toBeChecked()
      expect(screen.getByText('PHB')).toBeInTheDocument()
      expect(screen.getByText('Strahd')).toBeInTheDocument()
    })

    it('preserves the active sort/filter when flattening', async () => {
      const books = [
        makeBook({ id: 'b1', title: 'Zeta', category: 'core', page_count: 5 }),
        makeBook({ id: 'b2', title: 'Alpha', category: 'adventure', page_count: 500 }),
      ]
      serveSystem(makeSystem(books))
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      // Sort by page count ascending, then flatten.
      await userEvent.selectOptions(screen.getByLabelText('Sort'), 'page_count')
      await userEvent.click(screen.getByRole('switch', { name: /group/i }))
      const titles = screen.getAllByText(/Alpha|Zeta/).map((n) => n.textContent)
      expect(titles.indexOf('Zeta')).toBeLessThan(titles.indexOf('Alpha'))
    })
  })

  describe('favorites filter', () => {
    it('shows the Favorites toggle in the filter modal', async () => {
      serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
      renderView()
      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'Filters' })).toBeInTheDocument()
      )
      await openBookFilters()
      expect(screen.getByRole('checkbox', { name: /Favorites/ })).toBeInTheDocument()
    })

    it('favorites filter hides non-favorite books', async () => {
      const favBook = makeBook({ id: 'fav-book', title: 'Favorite Book' })
      const otherBook = makeBook({ id: 'other-book', title: 'Other Book' })
      serveSystem(makeSystem([favBook, otherBook]))
      mockIsFavorite.mockImplementation(
        (type: string, id: string) => type === 'book' && id === 'fav-book'
      )

      renderView()
      await waitFor(() => expect(screen.getByText('Favorite Book')).toBeInTheDocument())

      await openBookFilters()
      await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))

      expect(screen.getByText('Favorite Book')).toBeInTheDocument()
      expect(screen.queryByText('Other Book')).not.toBeInTheDocument()
    })

    it('shows no-favorites hint when filter active and nothing matches', async () => {
      serveSystem(makeSystem([makeBook({ title: 'Unfavorited' })]))
      renderView()
      await waitFor(() => expect(screen.getByText('Unfavorited')).toBeInTheDocument())

      await openBookFilters()
      await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))

      expect(screen.queryByText('Unfavorited')).not.toBeInTheDocument()
      expect(screen.getByText(/no favorites here yet/i)).toBeInTheDocument()
    })
  })
})

describe('SystemDetailView — a search of only common words', () => {
  it('announces the note, not that nothing was found', async () => {
    const base = vi.mocked(api.get).getMockImplementation()
    vi.mocked(api.get).mockImplementation(((url: string, ...rest: unknown[]) =>
      url.startsWith('/search')
        ? Promise.resolve({ query: 'the', total: 0, results: [], common_words_only: true })
        : (base as unknown as (...a: unknown[]) => unknown)?.(url, ...rest)) as typeof api.get)
    renderView()
    await userEvent.type(await screen.findByLabelText(/search within/i), 'zz')
    await waitFor(() =>
      expect(screen.getAllByRole('status').map((el) => el.textContent?.trim())).toContain(
        'Common words are only matched in titles. Use quotes to search page text.'
      )
    )
    expect(screen.queryByText('No results found.')).toBeNull()
  })
})

describe('SystemDetailView — in-system search persistence', () => {
  const SESSION_KEY = 'grimoire:system:system-1:search-query'

  function setupSearchMock(resultTitle = 'Spell Compendium') {
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]), (url: string) => {
      if (url.includes('/search')) {
        return Promise.resolve({
          query: 'fireball',
          total: 1,
          results: [
            {
              id: 'b1',
              title: resultTitle,
              game_system: 'Test System',
              category: 'core',
              page_number: 7,
              snippet: 'A <mark>fireball</mark> spell.',
            },
          ],
          maps: [],
          tokens: [],
        })
      }
      return Promise.resolve({})
    })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    mockIsFavorite.mockReturnValue(false)
    sessionStorage.clear()
  })

  it('persists the search query to sessionStorage as the user types', async () => {
    setupSearchMock()
    renderView()
    await waitFor(() => screen.getByLabelText(/search within/i))

    await userEvent.type(screen.getByLabelText(/search within/i), 'fi')

    await waitFor(() => expect(sessionStorage.getItem(SESSION_KEY)).toBe(JSON.stringify('fi')))
  })

  it('re-runs the search on mount when returning with a stored query', async () => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify('fireball'))
    setupSearchMock('Spell Compendium')
    renderView({ restoreView: true })

    await waitFor(() => expect(screen.getByText('Spell Compendium')).toBeInTheDocument())
    expect(api.get).toHaveBeenCalledWith(expect.stringContaining('q=fireball'))
  })

  it('pre-fills the search input when returning to the view', async () => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify('fireball'))
    setupSearchMock()
    renderView({ restoreView: true })

    await waitFor(() => screen.getByLabelText(/search within/i))
    expect((screen.getByLabelText(/search within/i) as HTMLInputElement).value).toBe('fireball')
  })

  it('ignores a stored query on a fresh navigation', async () => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify('fireball'))
    setupSearchMock()
    renderView()

    await waitFor(() => screen.getByText('PHB'))
    // Box is empty and no search was issued — the book grid renders as normal.
    expect((screen.getByLabelText(/search within/i) as HTMLInputElement).value).toBe('')
    expect(mockGet.mock.calls.filter(([url]) => url.includes('/search'))).toHaveLength(0)
  })

  it('does not run a search on mount when the stored query is too short', async () => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify('x'))
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView({ restoreView: true })

    await waitFor(() => screen.getByText('PHB'))
    const searchCalls = mockGet.mock.calls.filter(([url]) => url.includes('/search'))
    expect(searchCalls).toHaveLength(0)
  })

  it('shows books matching the query above the page results', async () => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify('fireball'))
    // System has a book whose title matches the query.
    serveSystem(
      makeSystem([makeBook({ id: 'fb', title: 'Fireball Grimoire' }), makeBook({ title: 'PHB' })]),
      (url: string) => {
        if (url.includes('/search')) {
          return Promise.resolve({
            query: 'fireball',
            total: 1,
            results: [
              {
                id: 'b1',
                title: 'Spell Compendium',
                game_system: 'Test System',
                category: 'core',
                page_number: 7,
                snippet: 'A <mark>fireball</mark> spell.',
              },
            ],
            maps: [],
            tokens: [],
          })
        }
        return Promise.resolve({})
      }
    )
    renderView({ restoreView: true })

    // The matching book title appears (from the book grid, not the page hit).
    await waitFor(() => expect(screen.getByText('Fireball Grimoire')).toBeInTheDocument())
    // The "matching books" heading is shown.
    expect(screen.getByRole('heading', { name: /matching book/i })).toBeInTheDocument()
    // Page results still render below.
    expect(screen.getByText('Spell Compendium')).toBeInTheDocument()
    expect(screen.getByText(/in pages/i)).toBeInTheDocument()
  })

  it('shows no-results when neither a book nor a page matches', async () => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify('zzznomatch'))
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]), (url: string) => {
      if (url.includes('/search')) {
        return Promise.resolve({
          query: 'zzznomatch',
          total: 0,
          results: [],
          maps: [],
          tokens: [],
        })
      }
      return Promise.resolve({})
    })
    renderView({ restoreView: true })

    // Shown on the page, and said aloud by the list's live status.
    await waitFor(() => expect(screen.getAllByText(/no results found/i)).toHaveLength(2))
    expect(screen.getByRole('status', { name: '' })).toHaveTextContent(/no results found/i)
  })
})

describe('SystemDetailView — sort/filter persistence', () => {
  const FILTER_KEY = 'grimoire:system:system-1:book-filter'
  const storedFilter = { sort: 'year', order: 'desc', filters: {} }

  beforeEach(() => {
    vi.clearAllMocks()
    mockIsFavorite.mockReturnValue(false)
    sessionStorage.clear()
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
  })

  it('restores the stored sort/filter when returning to the view', async () => {
    sessionStorage.setItem(FILTER_KEY, JSON.stringify(storedFilter))
    renderView({ restoreView: true })

    await waitFor(() => screen.getByText('PHB'))
    // The sort select reflects the restored filter state rather than the default.
    expect((screen.getByLabelText(/^sort$/i) as HTMLInputElement).value).toBe('year')
  })

  it('ignores the stored sort/filter on a fresh navigation', async () => {
    sessionStorage.setItem(FILTER_KEY, JSON.stringify(storedFilter))
    renderView()

    await waitFor(() => screen.getByText('PHB'))
    expect((screen.getByLabelText(/^sort$/i) as HTMLInputElement).value).toBe('title')
  })

  it('restores an active filter, not just the sort, when returning', async () => {
    // A favourites-only filter hides the (non-favourite) book on return…
    sessionStorage.setItem(
      FILTER_KEY,
      JSON.stringify({ sort: 'title', order: 'asc', filters: { favorites: true } })
    )
    renderView({ restoreView: true })

    await waitFor(() => screen.getByLabelText(/^sort$/i))
    expect(screen.queryByText('PHB')).not.toBeInTheDocument()
  })

  it('does not apply a stored filter on a fresh navigation', async () => {
    // …but the same stored filter is ignored when arriving fresh.
    sessionStorage.setItem(
      FILTER_KEY,
      JSON.stringify({ sort: 'title', order: 'asc', filters: { favorites: true } })
    )
    renderView()

    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
  })
})

describe('SystemDetailView — book view mode', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    localStorage.clear()
    mockIsFavorite.mockReturnValue(false)
  })

  it('defaults books to list view and cycles list → card → compact via the toggle', async () => {
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    const toggle = screen.getByRole('button', { name: /change view/i })
    expect(toggle).toHaveAccessibleName(/list/i)

    await userEvent.click(toggle)
    expect(toggle).toHaveAccessibleName(/cards/i)
    expect(sessionStorage.getItem('grimoire:view-mode:book')).toBe('card')

    await userEvent.click(toggle)
    expect(toggle).toHaveAccessibleName(/compact/i)
    // Books still render in card/compact grid layouts.
    expect(screen.getByText('PHB')).toBeInTheDocument()
  })
})

describe('SystemDetailView — book editor categories', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockIsFavorite.mockReturnValue(false)
  })

  it('passes the distinct set of in-use categories to the book editor', async () => {
    const books = [
      makeBook({ id: 'b1', title: 'PHB', category: 'core' }),
      makeBook({ id: 'b2', title: 'CoS', category: 'adventure' }),
      makeBook({ id: 'b3', title: 'Homebrew Doc', category: 'my-custom' }),
      makeBook({ id: 'b4', title: 'DMG', category: 'core' }), // duplicate slug
    ]
    serveSystem(makeSystem(books))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    // Open the editor for the first book via its actions menu → Edit metadata.
    fireEvent.click(screen.getAllByRole('button', { name: /more actions/i })[0])
    fireEvent.click(screen.getByRole('menuitem', { name: /edit metadata/i }))
    await waitFor(() => expect(screen.getByTestId('book-editor')).toBeInTheDocument())

    const props = bookEditorProps.mock.calls.at(-1)![0]
    expect(props.existingCategories).toEqual(['adventure', 'core', 'my-custom'])
  })
})

describe('SystemDetailView — header, tag filter, and bulk actions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockIsFavorite.mockReturnValue(false)
    mockPatch.mockResolvedValue({})
  })

  it('renders publisher links and plain-text publishers in the header', async () => {
    const system = makeSystem([makeBook({ title: 'PHB' })])
    system.publishers = [{ name: 'WotC', url: 'https://wotc.com' }, { name: 'TSR' }]
    serveSystem(system)
    renderView()

    await waitFor(() => expect(screen.getByText('Published by')).toBeInTheDocument())
    expect(screen.getByRole('link', { name: /^WotC/ })).toHaveAttribute('href', 'https://wotc.com')
    expect(screen.getByRole('link', { name: /^WotC/ })).toHaveAttribute(
      'rel',
      'noopener noreferrer'
    )
    expect(screen.getByText('TSR', { exact: false })).toBeInTheDocument()
  })

  it('toggles a tag filter (from the modal) and hides books lacking that tag', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Tagged', tags: ['spooky'] }),
        makeBook({ id: 'b2', title: 'Untagged', tags: [] }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Tagged')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 1 tags' }))
    await userEvent.click(screen.getByRole('checkbox', { name: /^spooky$/i }))
    expect(screen.getByText('Tagged')).toBeInTheDocument()
    expect(screen.queryByText('Untagged')).not.toBeInTheDocument()
  })

  it('spells tag options as the shelf does, without fetching every tag', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Rogues', tags: ['NPC', 'iOS Games'] }),
        makeBook({ id: 'b2', title: 'Fens', tags: ['swamp'] }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Rogues')).toBeInTheDocument())
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 1 tags' }))
    // As written, not title-cased from the key ("Npc", "Ios Games").
    for (const name of ['NPC', 'iOS Games', 'swamp']) {
      expect(screen.getByRole('checkbox', { name })).toBeInTheDocument()
    }
    // The page labels them from its own shelf's facets: the library-wide tag
    // list, with every tag's count, is not asked for.
    expect(tagsApi.list).not.toHaveBeenCalled()
  })

  it('adds a tag applied in bulk to the menu, spelt as the server has it', async () => {
    const books = [makeBook({ id: 'b1', title: 'PHB', tags: ['old'] })]
    serveSystem(makeSystem(books))
    vi.mocked(bulk.addTags as unknown as Mock).mockImplementation(async () => {
      // The server keeps the spelling it was given the first time.
      books[0].tags = ['old', 'FRESH']
      return { updated: ['b1'], errors: [], tags: { b1: ['old', 'FRESH'] } }
    })
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
    const facetCalls = () =>
      mockGet.mock.calls.filter(([url]) => String(url).endsWith('/book-facets')).length
    const before = facetCalls()

    fireEvent.click(screen.getByRole('button', { name: /select/i }))
    fireEvent.click(screen.getByRole('button', { name: /select phb/i }))
    fireEvent.click(screen.getByText('bulk-apply-tags'))
    await waitFor(() => expect(facetCalls()).toBe(before + 1))

    fireEvent.click(screen.getByRole('button', { name: /done|cancel/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 1 tags' }))
    expect(await screen.findByRole('checkbox', { name: 'FRESH' })).toBeInTheDocument()
  })

  it('keeps the tag menu when refreshing it fails', async () => {
    serveSystem(makeSystem([makeBook({ id: 'b1', title: 'PHB', tags: ['NPC'] })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
    const facetCalls = () =>
      mockGet.mock.calls.filter(([url]) => String(url).endsWith('/book-facets')).length
    const before = facetCalls()
    // The refresh after the bulk add fails; the menu keeps what it had.
    const served = mockGet.getMockImplementation()!
    mockGet.mockImplementation((url: string, ...rest: unknown[]) =>
      String(url).endsWith('/book-facets')
        ? Promise.reject(new Error('Server error'))
        : served(url, ...rest)
    )
    fireEvent.click(screen.getByRole('button', { name: /select/i }))
    fireEvent.click(screen.getByRole('button', { name: /select phb/i }))
    fireEvent.click(screen.getByText('bulk-apply-tags'))
    await waitFor(() => expect(facetCalls()).toBe(before + 1))
    fireEvent.click(screen.getByRole('button', { name: /done|cancel/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 1 tags' }))
    expect(screen.getByRole('checkbox', { name: 'NPC' })).toBeInTheDocument()
  })

  it('lists all system tags as filter options in the modal', async () => {
    const tags = Array.from({ length: 20 }, (_, i) => `tag-${String(i).padStart(2, '0')}`)
    serveSystem(makeSystem([makeBook({ title: 'PHB', tags })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 1 tags' }))
    // All tags are available as checkboxes in the dropdown (scrolls; no cap).
    expect(screen.getByRole('checkbox', { name: /^tag-19$/i })).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: /^tag-00$/i })).toBeInTheDocument()
  })

  it('filters books by genre from the modal', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Fantasy Book', genres: ['Fantasy'] }),
        makeBook({ id: 'b2', title: 'Horror Book', genres: ['Horror'] }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Fantasy Book')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Genre' }), 'Fantasy')
    expect(screen.getByText('Fantasy Book')).toBeInTheDocument()
    expect(screen.queryByText('Horror Book')).not.toBeInTheDocument()
  })

  it('builds a grouped tag filter: spooky AND (dungeon OR cave)', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Spooky Cave', tags: ['spooky', 'cave'] }),
        makeBook({ id: 'b2', title: 'Spooky Field', tags: ['spooky', 'field'] }),
        makeBook({ id: 'b3', title: 'Sunny Cave', tags: ['cave'] }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Spooky Cave')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 1 tags' }))
    await userEvent.click(screen.getByRole('checkbox', { name: /^spooky$/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Add group' }))
    await userEvent.click(screen.getByRole('button', { name: 'Group 2 tags' }))
    await userEvent.click(screen.getByRole('checkbox', { name: /^cave$/i }))

    expect(screen.getByText('Spooky Cave')).toBeInTheDocument()
    expect(screen.queryByText('Spooky Field')).not.toBeInTheDocument()
    expect(screen.queryByText('Sunny Cave')).not.toBeInTheDocument()
  })

  it('re-sorts books when the sort control changes', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Zeta', page_count: 5 }),
        makeBook({ id: 'b2', title: 'Alpha', page_count: 500 }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())
    // Default sort is title asc → Alpha before Zeta.
    let titles = screen.getAllByText(/Alpha|Zeta/).map((n) => n.textContent)
    expect(titles.indexOf('Alpha')).toBeLessThan(titles.indexOf('Zeta'))
    // Sort by page count ascending → Zeta (5) before Alpha (500).
    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'page_count')
    titles = screen.getAllByText(/Alpha|Zeta/).map((n) => n.textContent)
    expect(titles.indexOf('Zeta')).toBeLessThan(titles.indexOf('Alpha'))
  })

  it('sorts by date added newest first and filters to recent books across categories', async () => {
    const ago = (days: number) => new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString()
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Ancient', category: 'core', added_at: ago(90) }),
        makeBook({ id: 'b2', title: 'Fresh', category: 'core', added_at: ago(1) }),
        makeBook({ id: 'b3', title: 'Hot Module', category: 'adventures', added_at: ago(2) }),
        makeBook({ id: 'b4', title: 'Legacy', category: 'adventures', added_at: null }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Fresh')).toBeInTheDocument())
    // Recent books carry the badge; older and undated ones do not.
    expect(screen.getAllByRole('img', { name: 'New' })).toHaveLength(2)

    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'added_at')
    // The new order comes back from the server.
    await waitFor(() =>
      expect(screen.getAllByText(/^(Ancient|Fresh)$/).map((n) => n.textContent)).toEqual([
        'Fresh',
        'Ancient',
      ])
    )

    await openBookFilters()
    await userEvent.click(screen.getByLabelText('Recently added (last 7 days)'))
    await waitFor(() => expect(screen.queryByText('Ancient')).not.toBeInTheDocument())
    expect(screen.queryByText('Legacy')).not.toBeInTheDocument()
    expect(screen.getByText('Fresh')).toBeInTheDocument()
    expect(screen.getByText('Hot Module')).toBeInTheDocument()
  })

  it('saves a books filter preset via the modal', async () => {
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Filters' }))
    await userEvent.type(screen.getByLabelText('Name this filter'), 'My Books View')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith(
        '/saved-filters',
        expect.objectContaining({ scope: 'books', name: 'My Books View' })
      )
    )
  })

  it('applies the default books preset on load', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'Clean', is_explicit: false }),
        makeBook({ id: 'b2', title: 'Spicy', is_explicit: true }),
      ]),
      (url: string) =>
        Promise.resolve(
          url.includes('/saved-filters')
            ? {
                filters: [
                  {
                    id: 'd1',
                    scope: 'books',
                    name: 'Default',
                    is_default: true,
                    state: { sort: 'title', order: 'asc', filters: { explicit: true } },
                  },
                ],
              }
            : {}
        )
    )
    renderView()
    // The default filter (explicit only) is applied on load, hiding "Clean".
    await waitFor(() => expect(screen.getByText('Spicy')).toBeInTheDocument())
    expect(screen.queryByText('Clean')).not.toBeInTheDocument()
    // The shelf was never fetched unfiltered first.
    const bookCalls = mockGet.mock.calls.map(([u]) => u).filter((u) => u.includes('/books?'))
    expect(bookCalls.every((u) => u.includes('explicit=true'))).toBe(true)
  })

  it("leaves the Library's default books preset out of an Armory shelf", async () => {
    // Only the Library's scope holds a default; the Armory's is empty.
    serveSystem(
      {
        ...makeSystem([
          makeBook({ id: 'b1', title: 'Clean', is_explicit: false }),
          makeBook({ id: 'b2', title: 'Spicy', is_explicit: true }),
        ]),
        game_type: 'wargame',
      },
      (url: string) =>
        Promise.resolve(
          url === '/saved-filters?scope=books'
            ? {
                filters: [
                  {
                    id: 'd1',
                    scope: 'books',
                    name: 'Default',
                    is_default: true,
                    state: { sort: 'title', order: 'asc', filters: { explicit: true } },
                  },
                ],
              }
            : { filters: [] }
        )
    )
    renderView({ section: '/armory' })
    // Unfiltered: both books show, and the Armory's own scope was asked for.
    await waitFor(() => expect(screen.getByText('Clean')).toBeInTheDocument())
    expect(screen.getByText('Spicy')).toBeInTheDocument()
    expect(mockGet).toHaveBeenCalledWith('/saved-filters?scope=armory-books')
    expect(mockGet).not.toHaveBeenCalledWith('/saved-filters?scope=books')
  })

  it('applies bulk tags to the selected books', async () => {
    serveSystem(
      makeSystem([
        makeBook({ id: 'b1', title: 'PHB', tags: ['old'] }),
        makeBook({ id: 'b2', title: 'DMG', tags: [] }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /select/i }))
    fireEvent.click(screen.getByRole('button', { name: /select phb/i }))
    fireEvent.click(screen.getByRole('button', { name: /select dmg/i }))
    expect(screen.getByTestId('bulk-count').textContent).toBe('2')

    fireEvent.click(screen.getByText('bulk-apply-tags'))

    // Issue #270: both books go in one request rather than a PATCH each; the
    // server merges the new tag onto each book's existing tags.
    await waitFor(() => expect(bulk.addTags).toHaveBeenCalledTimes(1))
    expect(bulk.addTags).toHaveBeenCalledWith('book', ['b1', 'b2'], ['fresh'])
    expect(api.patch).not.toHaveBeenCalled()
    // Issue #256: the selection survives applying tags, so another tag can be
    // added to the same batch without re-picking every book.
    await waitFor(() => expect(bulk.addTags).toHaveBeenCalledTimes(1))
    expect(screen.getByTestId('bulk-count').textContent).toBe('2')
  })

  it('applies bulk edits from the bulk edit modal', async () => {
    serveSystem(makeSystem([makeBook({ id: 'b1', title: 'PHB', year: 2014 })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: /select/i }))
    fireEvent.click(screen.getByRole('button', { name: /select phb/i }))
    fireEvent.click(screen.getByText('bulk-edit'))
    expect(screen.getByTestId('bulk-edit-modal')).toBeInTheDocument()

    fireEvent.click(screen.getByText('bulk-save'))
    // Edits merge into the book and the modal closes, but issue #256 keeps the
    // bulk bar and the selection up so a mistake can be corrected immediately.
    await waitFor(() => expect(screen.queryByTestId('bulk-edit-modal')).not.toBeInTheDocument())
    expect(screen.getByTestId('bulk-bar')).toBeInTheDocument()
    expect(screen.getByTestId('bulk-count').textContent).toBe('1')
  })
})

describe('SystemDetailView — system containers (issues #261, #262)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    mockIsFavorite.mockReturnValue(false)
  })

  const makeContainer = (over: Fixture = {}) => ({
    ...makeSystem([]),
    id: 'system-1',
    name: 'one-page-rpgs',
    is_one_page: true,
    container_kind: 'one-page',
    children: [
      { id: 'c1', name: 'Honey Heist', book_count: 1, tags: [], genres: [] },
      { id: 'c2', name: 'Lasers And Feelings', book_count: 1, tags: [], genres: [] },
    ],
    ...over,
  })

  it('renders the container children as systems instead of a book list', async () => {
    serveSystem(makeContainer())
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())
    expect(screen.getByText('Lasers And Feelings')).toBeInTheDocument()
  })

  it('prettifies the container name in the heading', async () => {
    serveSystem(makeContainer())
    renderView()
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'One Page RPGs' })).toBeInTheDocument()
    )
  })

  it('child system card is a real link to the system route', async () => {
    serveSystem(makeContainer())
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())
    // SystemCard now uses a CardLink overlay (real anchor) instead of an onClick
    // that called navigate(). Middle-click / ctrl-click opens in a new tab natively.
    const link = screen.getByRole('link', { name: /Honey Heist,/ })
    expect(link).toHaveAttribute('href', '/library/system/c1')
  })

  // Issue #500: the container grid carries the library toolbar, and a bulk tag
  // lands on the children shown without a refetch.
  it('bulk tags container children in place', async () => {
    serveSystem(makeContainer())
    vi.mocked(bulk.addTags as unknown as Mock).mockResolvedValue({ tags: { c1: ['fresh'] } })
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'Filters' })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Select' }))
    await userEvent.click(screen.getByRole('button', { name: 'Select Honey Heist' }))
    await userEvent.click(screen.getByText('bulk-apply-tags'))

    await waitFor(() => expect(bulk.addTags).toHaveBeenCalledWith('system', ['c1'], ['fresh']))
    await waitFor(() =>
      expect(screen.getByRole('link', { name: /fresh/i })).toHaveAttribute(
        'href',
        expect.stringContaining('tag=fresh')
      )
    )
  })

  it('navigates back to the library from a container', async () => {
    serveSystem(makeContainer())
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())
    await userEvent.click(screen.getByText('Back to Library'))
    expect(mockNavigate).toHaveBeenCalledWith('/library', { state: { restoreView: true } })
  })

  // Issue #498: a container inside another container goes back to its parent,
  // not the library root.
  it('navigates back to the parent from a nested container', async () => {
    serveSystem(
      makeContainer({
        name: '5e',
        is_one_page: false,
        container_kind: 'parent',
        parent_id: 'container-dnd',
        parent_name: 'Dungeons & Dragons',
        parent_is_one_page: false,
      })
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())
    expect(screen.queryByText('Back to Library')).not.toBeInTheDocument()
    await userEvent.click(screen.getByText('Back to Dungeons & Dragons'))
    expect(mockNavigate).toHaveBeenCalledWith('/library/system/container-dnd', {
      state: { restoreView: true },
    })
  })

  it('counts the nested systems rather than books', async () => {
    serveSystem(makeContainer())
    renderView()
    await waitFor(() =>
      expect(screen.getByText('2 systems in this collection')).toBeInTheDocument()
    )
  })

  // Issue #446: books in the container's shared-library/ folder (and books
  // linked onto it) are listed under its systems, in the book view.
  it("lists a container's own books under its systems", async () => {
    serveSystem(
      makeContainer({
        name: 'Dungeons & Dragons',
        is_one_page: false,
        container_kind: 'parent',
        book_count: 1,
        category_depth: 3,
        books: [
          makeBook({
            title: 'Forgotten Realms',
            relative_path: 'books/Dungeons & Dragons/shared-library/core/fr.pdf',
          }),
        ],
      })
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Forgotten Realms')).toBeInTheDocument())
    expect(screen.getByText('Honey Heist')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Shared books' })).toBeInTheDocument()
    // The shelf brings its own grouping and collapse controls.
    expect(screen.getByRole('button', { name: /collapse all/i })).toBeInTheDocument()
  })

  it("keeps one select mode at a time between a container's systems and books", async () => {
    serveSystem(
      makeContainer({
        name: 'Dungeons & Dragons',
        is_one_page: false,
        container_kind: 'parent',
        book_count: 1,
        category_depth: 3,
        books: [
          makeBook({
            title: 'Forgotten Realms',
            relative_path: 'books/Dungeons & Dragons/shared-library/core/fr.pdf',
          }),
        ],
      })
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Forgotten Realms')).toBeInTheDocument())
    // The toggle reads "Cancel" while its select mode is on.
    const [systemsToggle, booksToggle] = screen.getAllByRole('button', { name: 'Select' })
    await userEvent.click(booksToggle)
    await waitFor(() => expect(booksToggle).toHaveAccessibleName('Cancel'))
    await userEvent.click(systemsToggle)
    await waitFor(() => expect(systemsToggle).toHaveAccessibleName('Cancel'))
    await waitFor(() => expect(booksToggle).toHaveAccessibleName('Select'))
    await userEvent.click(booksToggle)
    await waitFor(() => expect(booksToggle).toHaveAccessibleName('Cancel'))
    await waitFor(() => expect(systemsToggle).toHaveAccessibleName('Select'))
  })

  it('shows no book shelf for a container without books of its own', async () => {
    serveSystem(makeContainer({ book_count: 0 }))
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())
    expect(screen.queryByRole('heading', { name: 'Shared books' })).not.toBeInTheDocument()
  })

  it('falls back to the normal book view when a container has no children yet', async () => {
    serveSystem({
      ...makeSystem([makeBook({ title: 'Loose Book' })]),
      container_kind: 'parent',
      children: [],
    })
    renderView()
    await waitFor(() => expect(screen.getByText('Loose Book')).toBeInTheDocument())
  })

  it('renders an ordinary system as a book list', async () => {
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
  })
  // Issue #296: the child-systems grid is driven by the "system" view-mode
  // preference, not the "book" one, so the two settings stay independent.
  it('cycles the container grid through the system view mode, not the book one', async () => {
    serveSystem(makeContainer())
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())

    // Systems default to card view (books default to list).
    const toggle = screen.getByRole('button', { name: /change view/i })
    expect(toggle).toHaveAccessibleName(/cards/i)

    await userEvent.click(toggle)
    expect(toggle).toHaveAccessibleName(/compact/i)
    expect(sessionStorage.getItem('grimoire:view-mode:system')).toBe('compact')
    // The book preference is untouched by cycling the system grid.
    expect(sessionStorage.getItem('grimoire:view-mode:book')).toBeNull()
  })

  it('leaves the book view mode alone when the system view mode is set', async () => {
    sessionStorage.setItem('grimoire:view-mode:system', 'compact')
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    // Books still use their own default (list), not the system setting.
    expect(screen.getByRole('button', { name: /change view/i })).toHaveAccessibleName(/list/i)
  })

  it('reflects a container cover upload without leaving the view', async () => {
    serveSystem(makeContainer())
    mockUpload.mockResolvedValue({ cover_image: 'system-1.png' })
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())

    await userEvent.click(screen.getByText('Cover image'))
    const file = new File([new Uint8Array([137, 80, 78, 71])], 'c.png', { type: 'image/png' })
    // The cover now goes through the image picker dialog rather than a bare input.
    await userEvent.click(screen.getByText('Choose image'))
    // The picker opens on browsing the library (issue #891); switch to upload.
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }))
    await userEvent.upload(screen.getByTestId('image-picker-input'), file)
    await userEvent.click(screen.getByText('Set image'))

    await waitFor(() => expect(api.upload).toHaveBeenCalledWith('/systems/system-1/cover', file))
    // Still on the container view, now showing the uploaded art.
    expect(screen.getByText('Honey Heist')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('cover-preview')).toBeInTheDocument())
  })
})

describe('SystemDetailView — collapse and expand all categories', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    mockIsFavorite.mockReturnValue(false)
  })

  const twoCategories = () =>
    makeSystem([
      makeBook({ title: 'PHB', category: 'core', relative_path: 'books/TestSystem/core/phb.pdf' }),
      makeBook({
        title: 'Strahd',
        category: 'adventure',
        relative_path: 'books/TestSystem/adventure/cos.pdf',
      }),
    ])

  it('hides every category body on collapse all, and restores it on expand all', async () => {
    serveSystem(twoCategories())
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
    expect(screen.getByText('Strahd')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /collapse all/i }))
    expect(screen.queryByText('PHB')).not.toBeInTheDocument()
    expect(screen.queryByText('Strahd')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /expand all/i }))
    expect(screen.getByText('PHB')).toBeInTheDocument()
    expect(screen.getByText('Strahd')).toBeInTheDocument()
  })

  // Issue: both buttons used to set the category state alone, so a subfolder
  // left open stayed open under a collapsed category and was there again the
  // moment the category reopened.
  it('reaches the subfolders too, in both directions', async () => {
    serveSystem(
      makeSystem([
        makeBook({
          title: 'Bestiary',
          category: 'core',
          relative_path: 'books/TestSystem/core/monsters/bestiary.pdf',
        }),
      ])
    )
    renderView()
    await waitFor(() => expect(screen.getByText('Bestiary')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: /collapse all/i }))
    expect(JSON.parse(sessionStorage.getItem('grimoire:system:system-1:subfolders')!)).toEqual([
      'core::monsters',
    ])

    // Reopening the category must not bring the subfolder back open with it.
    await userEvent.click(screen.getByRole('button', { name: /^core rulebooks/i }))
    expect(screen.getByRole('button', { name: /^monsters/i })).toBeInTheDocument()
    expect(screen.queryByText('Bestiary')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /expand all/i }))
    expect(screen.getByText('Bestiary')).toBeInTheDocument()
    expect(JSON.parse(sessionStorage.getItem('grimoire:system:system-1:subfolders')!)).toEqual([])
  })
})

describe('SystemDetailView — category depth for a system inside a container', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    mockIsFavorite.mockReturnValue(false)
  })

  // books/Dungeons & Dragons/5e/… — one level deeper than a top-level system,
  // so both the category tree and the rescan scope shift by the container dir.
  const childBook = (over: Fixture = {}) =>
    makeBook({
      category: 'monster-manuals',
      relative_path: 'books/Dungeons & Dragons/5e/Monster Manuals/mm.pdf',
      ...over,
    })
  const childSystem = (books: Book[]) => ({
    ...makeSystem(books),
    name: 'Dungeons & Dragons 5e',
    parent_id: 'container-dnd',
    parent_name: 'Dungeons & Dragons',
  })

  it('heads a custom category with its own folder, not the system dir', async () => {
    // Previously "5e" was read as the category folder, so each custom category
    // slug produced another top-level "5e" heading with the real category
    // nested beneath it as a subfolder.
    serveSystem(childSystem([childBook({ title: 'Monster Manual' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('Monster Manual')).toBeInTheDocument())

    expect(screen.getByText('Monster Manuals')).toBeInTheDocument()
    expect(screen.queryByText('5e')).not.toBeInTheDocument()
  })

  it('scopes a rescan to the system folder, not the whole container', async () => {
    // A scope of "books/Dungeons & Dragons" would re-scan every edition in the
    // container rather than just this one.
    serveSystem(childSystem([childBook({ title: 'Monster Manual' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('Monster Manual')).toBeInTheDocument())

    const scopes = screen.getAllByTestId('rescan').map((n) => n.getAttribute('data-scope'))
    expect(scopes).toContain('books/Dungeons & Dragons/5e')
    expect(scopes).not.toContain('books/Dungeons & Dragons')
  })

  it('leaves a top-level system scoped to its own folder', async () => {
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    const scopes = screen.getAllByTestId('rescan').map((n) => n.getAttribute('data-scope'))
    expect(scopes).toContain('books/TestSystem')
  })
})

describe('SystemDetailView — back navigation from a nested system', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    mockIsFavorite.mockReturnValue(false)
  })

  it('returns to the parent system rather than the library root', async () => {
    serveSystem({
      ...makeSystem([makeBook({ title: 'PHB' })]),
      parent_id: 'container-9',
      parent_name: 'Dungeons & Dragons',
      parent_is_one_page: false,
    })
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('link', { name: /back to dungeons & dragons/i }))
    expect(screen.getByTestId('location')).toHaveTextContent(
      '/library/system/container-9|{"restoreView":true}'
    )
  })

  it('prettifies a one-page collection name in the back label', async () => {
    serveSystem({
      ...makeSystem([makeBook({ title: 'Honey Heist' })]),
      parent_id: 'container-op',
      parent_name: 'one-page-rpgs',
      parent_is_one_page: true,
    })
    renderView()
    await waitFor(() => expect(screen.getByText('Honey Heist')).toBeInTheDocument())

    expect(screen.getByText('Back to One Page RPGs')).toBeInTheDocument()
  })

  it('a top-level system still goes back to the library', async () => {
    serveSystem(makeSystem([makeBook({ title: 'PHB' })]))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('link', { name: /back to library/i }))
    // The restoreView flag is what tells the library this is a *return*, so it
    // shows the filters the user had rather than re-applying their default.
    expect(screen.getByTestId('location')).toHaveTextContent('/library|{"restoreView":true}')
  })
})

describe('SystemDetailView variant promotion', () => {
  beforeEach(() => {
    bookEditorProps.mockClear()
  })

  // The case this exists for: the two copies live in different categories, so
  // after promoting, the row the user was editing is gone from "core" and a new
  // row exists under "starter-set". Nothing local can express that - the view
  // has to refetch and follow the promoted id.
  it('refetches and re-opens the editor on the newly promoted book', async () => {
    const before = [makeBook({ id: 'b1', title: 'PHB', category: 'core', variant_count: 1 })]
    const after = [
      makeBook({ id: 'b2', title: 'PHB Starter', category: 'starter-set', variant_count: 1 }),
    ]
    serveSystem(makeSystem(before))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    fireEvent.click(screen.getAllByRole('button', { name: /more actions/i })[0])
    fireEvent.click(screen.getByRole('menuitem', { name: /edit metadata/i }))
    await waitFor(() => expect(screen.getByTestId('book-editor')).toBeInTheDocument())

    // The promoted copy is the row that exists now.
    serveSystem(makeSystem(after))
    const props = bookEditorProps.mock.calls.at(-1)![0]
    props.onVariantsChanged('b2')

    // The list reflects the promotion...
    await waitFor(() => expect(screen.getByText('PHB Starter')).toBeInTheDocument())
    expect(screen.queryByText('PHB')).not.toBeInTheDocument()
    // ...and the editor followed it to the new main, in its new category.
    await waitFor(() => {
      const latest = bookEditorProps.mock.calls.at(-1)![0]
      expect(latest.book.id).toBe('b2')
      expect(latest.book.category).toBe('starter-set')
    })
  })

  it('refetches without re-opening an editor for a non-promoting change', async () => {
    const books = [makeBook({ id: 'b1', title: 'PHB', category: 'core', variant_count: 1 })]
    serveSystem(makeSystem(books))
    renderView()
    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    fireEvent.click(screen.getAllByRole('button', { name: /more actions/i })[0])
    fireEvent.click(screen.getByRole('menuitem', { name: /edit metadata/i }))
    await waitFor(() => expect(screen.getByTestId('book-editor')).toBeInTheDocument())

    mockGet.mockClear()
    const props = bookEditorProps.mock.calls.at(-1)![0]
    // An unlink reports no new main id.
    props.onVariantsChanged(null)
    // The summary and the shelf's books both come back fresh.
    await waitFor(() =>
      expect(api.get).toHaveBeenCalledWith('/systems/system-1?include_books=false')
    )
    await waitFor(() =>
      expect(api.get).toHaveBeenCalledWith(expect.stringMatching(/^\/systems\/system-1\/books\?/))
    )
  })
})

describe('SystemDetailView — long systems start collapsed', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    mockIsFavorite.mockReturnValue(false)
  })

  const longSystem = (coreCount: number) =>
    makeSystem([
      ...Array.from({ length: coreCount }, (_, i) =>
        makeBook({ id: `core-${i}`, title: `Core ${i}`, category: 'core' })
      ),
      ...Array.from({ length: 26 }, (_, i) =>
        makeBook({ id: `adv-${i}`, title: `Adventure ${i}`, category: 'adventure' })
      ),
    ])

  it('keeps a small core open and collapses the other categories', async () => {
    serveSystem(longSystem(3))
    renderView()
    await waitFor(() => expect(screen.getByText('Core 0')).toBeInTheDocument())
    expect(screen.queryByText('Adventure 0')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^adventures & modules/i })).toHaveAttribute(
      'aria-expanded',
      'false'
    )

    // The user's toggle wins over the default and is remembered.
    await userEvent.click(screen.getByRole('button', { name: /^adventures & modules/i }))
    expect(screen.getByText('Adventure 0')).toBeInTheDocument()
    expect(JSON.parse(sessionStorage.getItem('grimoire:system:system-1:collapsed')!)).toEqual([])
  })

  it('collapses core too when it holds more than a few books', async () => {
    serveSystem(longSystem(6))
    renderView()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^core rulebooks/i })).toBeInTheDocument()
    )
    expect(screen.queryByText('Core 0')).not.toBeInTheDocument()
    expect(screen.queryByText('Adventure 0')).not.toBeInTheDocument()
  })

  it('opens the categories again when a filter narrows the list', async () => {
    mockIsFavorite.mockImplementation((type: string, id: string) => id === 'adv-4')
    serveSystem(longSystem(3))
    renderView()
    await waitFor(() => expect(screen.getByText('Core 0')).toBeInTheDocument())
    expect(screen.queryByText('Adventure 4')).not.toBeInTheDocument()

    await openBookFilters()
    await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))
    await waitFor(() => expect(screen.getByText('Adventure 4')).toBeInTheDocument())
  })
})

describe('SystemDetailView — pinning', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
  })

  it('pins the system to the top of the library', async () => {
    serveSystem(
      makeSystem([makeBook({ title: 'PHB', relative_path: 'books/TestSystem/core/phb.pdf' })])
    )
    renderView()
    const pin = await screen.findByRole('button', { name: 'Pin Test System' })
    expect(pin).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(pin)
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/pins', { collection: 'systems', target: 'system-1' })
    )
  })
})
