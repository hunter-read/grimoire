import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import SystemDetailRoute from '../components/SystemDetailRoute'
import api from '../api'
import { fakeShelfGet } from '../test/fakeBrowseApi'

// Moving between two systems on the same route - here a child system's "Back
// to <container>" link - must not carry one system's search, grouping or
// filter into the other, on screen or in session storage.

const mockGet = vi.mocked(api.get) as unknown as Mock

vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    patch: vi.fn(() => Promise.resolve({})),
    post: vi.fn(() => Promise.resolve({})),
    delete: vi.fn(() => Promise.resolve({})),
    upload: vi.fn(() => Promise.resolve({})),
  },
  bulk: {},
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
  mediaUrl: (path: string) => `http://localhost${path}`,
  imageSources: { thumbUrl: () => null },
  compendium: {
    get: vi.fn(() =>
      Promise.resolve({ system_id: 's', packs: [], sheets: [], content_types: [], can_edit: false })
    ),
  },
}))

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', role: 'player' } }),
}))
vi.mock('../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false, toggleFavorite: vi.fn() }),
}))
vi.mock('../components/FavoriteButton', () => ({ default: () => null }))
vi.mock('../components/RescanButton', () => ({ default: () => null }))

const system = (over: Record<string, unknown>) => ({
  slug: '',
  description: '',
  publishers: [],
  tags: [],
  genre: '',
  cover_image: '',
  cover_book_id: null,
  is_explicit: false,
  ...over,
})

const book = (id: string, title: string, path: string, year: number) => ({
  id,
  title,
  category: 'core',
  page_count: 10,
  year,
  tags: [],
  relative_path: path,
})

// Two books each, so a sort shows up as an order.
const ALPHA_BOOKS = [
  book('a1', 'Alpha Atlas', 'books/Alpha/core/atlas.pdf', 2001),
  book('a2', 'Alpha Bestiary', 'books/Alpha/core/bestiary.pdf', 2005),
]
const BETA_BOOKS = [book('b1', 'Beta Core', 'books/Alpha/Beta/core/core.pdf', 2010)]
const ALPHA = system({ id: 'sys-a', name: 'Alpha', books: ALPHA_BOOKS })
const BETA = system({
  id: 'sys-b',
  name: 'Beta',
  parent_id: 'sys-a',
  parent_name: 'Alpha',
  books: BETA_BOOKS,
})

// Only Beta's search finds anything, so a result on Alpha's page can only be
// Beta's left behind.
const HITS: Record<string, string> = { 'sys-b': 'Dragon Lore' }
const search = (url: string) => {
  const title = HITS[new URLSearchParams(url.split('?')[1]).get('system_id') || '']
  return Promise.resolve({
    query: 'dragon',
    total: title ? 1 : 0,
    results: title
      ? [
          {
            id: 'hit',
            title,
            game_system: 'Alpha',
            category: 'core',
            page_number: 3,
            snippet: 'A <mark>dragon</mark>.',
          },
        ]
      : [],
    maps: [],
    tokens: [],
  })
}

const shelfGet = (sys: typeof ALPHA, books: typeof ALPHA_BOOKS, fallback: (u: string) => unknown) =>
  fakeShelfGet({ system: sys, books, fallback } as unknown as Parameters<typeof fakeShelfGet>[0])

function LocationProbe() {
  const { pathname } = useLocation()
  return <div data-testid="location">{pathname}</div>
}

const key = (id: string, part: string) => `grimoire:system:${id}:${part}`
const stored = (id: string, part: string): unknown => {
  const raw = sessionStorage.getItem(key(id, part))
  return raw === null ? null : JSON.parse(raw)
}

const serve = (alpha: typeof ALPHA, alphaBooks: typeof ALPHA_BOOKS) =>
  mockGet.mockImplementation(
    shelfGet(
      alpha,
      alphaBooks,
      shelfGet(BETA, BETA_BOOKS, (url) =>
        url.startsWith('/search') ? search(url) : Promise.resolve({})
      )
    )
  )

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/library/system/:systemId" element={<SystemDetailRoute />} />
      </Routes>
      <LocationProbe />
    </MemoryRouter>
  )

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  serve(ALPHA, ALPHA_BOOKS)
})

describe('SystemDetailView - moving between systems on the same route', () => {
  it("shows the container's own shelf, search, grouping and filter after leaving a child", async () => {
    // What Alpha was left at: ungrouped, newest first, no search.
    sessionStorage.setItem(key('sys-a', 'grouped'), JSON.stringify(false))
    sessionStorage.setItem(
      key('sys-a', 'book-filter'),
      JSON.stringify({ sort: 'year', order: 'desc', filters: {} })
    )
    sessionStorage.setItem(key('sys-a', 'search-query'), JSON.stringify(''))

    renderAt('/library/system/sys-b')

    // Beta: grouped by default, and searched.
    expect(await screen.findByText('Beta Core')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText(/search within/i), 'dragon')
    expect(await screen.findByText('Dragon Lore')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: /group/i })).toBeChecked()

    await userEvent.click(screen.getByText('Back to Alpha'))
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/library/system/sys-a')
    )

    // Alpha's shelf, newest first, with nothing from Beta's search.
    expect(await screen.findByText('Alpha Bestiary')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText(/^sort$/i)).toHaveValue('year'))
    const titles = screen
      .getAllByText(/^Alpha (Atlas|Bestiary)$/)
      .map((el) => el.textContent)
      .filter((t, i, all) => all.indexOf(t) === i)
    expect(titles).toEqual(['Alpha Bestiary', 'Alpha Atlas'])
    expect(screen.getByLabelText(/search within/i)).toHaveValue('')
    expect(screen.queryByText('Dragon Lore')).toBeNull()
    expect(screen.queryByText('Beta Core')).toBeNull()
    expect(screen.getByRole('switch', { name: /group/i })).not.toBeChecked()

    // Each system's keys still hold its own values.
    expect(stored('sys-a', 'search-query')).toBe('')
    expect(stored('sys-a', 'grouped')).toBe(false)
    expect(stored('sys-a', 'book-filter')).toMatchObject({ sort: 'year', order: 'desc' })
    expect(stored('sys-b', 'search-query')).toBe('dragon')
    expect(stored('sys-b', 'grouped')).not.toBe(false)
    expect((stored('sys-b', 'book-filter') as { sort?: string } | null)?.sort).not.toBe('year')
  })

  it("does not store a child's grouping under the container it goes back to", async () => {
    renderAt('/library/system/sys-b')

    expect(await screen.findByText('Beta Core')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('switch', { name: /group/i }))
    await waitFor(() => expect(stored('sys-b', 'grouped')).toBe(false))

    await userEvent.click(screen.getByText('Back to Alpha'))

    // Alpha has no grouping of its own yet, so it starts grouped.
    expect(await screen.findByText('Alpha Atlas')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: /group/i })).toBeChecked()
    expect(stored('sys-a', 'grouped')).toBeNull()
    expect(stored('sys-b', 'grouped')).toBe(false)
  })

  // The other way: from the container, through a child's card (a fresh visit).
  it("shows a child's own shelf and grouping after leaving its container", async () => {
    const containerBooks = [
      book('a1', 'Alpha Atlas', 'books/Alpha/shared-library/core/atlas.pdf', 2001),
    ]
    serve(
      system({
        id: 'sys-a',
        name: 'Alpha',
        container_kind: 'parent',
        book_count: 1,
        category_depth: 3,
        children: [{ id: 'sys-b', name: 'Beta', book_count: 1, tags: [], genres: [] }],
        books: containerBooks,
      }),
      containerBooks
    )
    // What Beta was left at: its sort, which a fresh visit does not restore.
    sessionStorage.setItem(
      key('sys-b', 'book-filter'),
      JSON.stringify({ sort: 'year', order: 'desc', filters: {} })
    )

    renderAt('/library/system/sys-a')

    // Alpha (a container has no in-system search): its own books' grouping off.
    expect(await screen.findByText('Alpha Atlas')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('switch', { name: /group/i }))
    await waitFor(() => expect(stored('sys-a', 'grouped')).toBe(false))

    await userEvent.click(screen.getByRole('link', { name: /^Beta,/ }))
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/library/system/sys-b')
    )

    // Beta's shelf, grouped as Beta never changed it, starting clean.
    expect(await screen.findByText('Beta Core')).toBeInTheDocument()
    expect(screen.queryByText('Alpha Atlas')).toBeNull()
    expect(screen.getByRole('switch', { name: /group/i })).toBeChecked()
    expect(screen.getByLabelText(/search within/i)).toHaveValue('')
    await waitFor(() => expect(screen.getByLabelText(/^sort$/i)).toHaveValue('title'))

    expect(stored('sys-a', 'grouped')).toBe(false)
    expect(stored('sys-b', 'grouped')).toBeNull()
  })
})

describe('SystemDetailView - a system opened in the wrong section', () => {
  // Favourites, campaigns and a gallery item's shelf link know only the
  // system's id, so they open a wargame under /library.
  const WAR = system({ id: 'sys-w', name: 'Warfare', game_type: 'wargame', books: ALPHA_BOOKS })
  const renderBoth = (path: string) =>
    render(
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          {['/library', '/armory'].flatMap((base) => [
            <Route key={base} path={`${base}/system/:systemId`} element={<SystemDetailRoute />} />,
            <Route
              key={`${base}-compendium`}
              path={`${base}/system/:systemId/compendium/:contentType?/:entryId?`}
              element={<SystemDetailRoute />}
            />,
          ])}
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    )

  it("moves a wargame to the Armory, with the Armory's saved filters", async () => {
    mockGet.mockImplementation(shelfGet(WAR, ALPHA_BOOKS, () => Promise.resolve({ filters: [] })))
    renderBoth('/library/system/sys-w')
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/armory/system/sys-w')
    )
    expect(await screen.findByText('Alpha Atlas')).toBeInTheDocument()
    expect(mockGet).toHaveBeenCalledWith('/saved-filters?scope=armory-books')
  })

  it('drops a Library default the first visit applied once it moves', async () => {
    // The Library's default shows explicit books only; the Armory has none. The
    // visit under /library may apply the Library's, but the move starts over.
    const books = [
      { ...book('w1', 'Clean Codex', 'armory/Warfare/core/clean.pdf', 2001), is_explicit: false },
      { ...book('w2', 'Spicy Codex', 'armory/Warfare/core/spicy.pdf', 2002), is_explicit: true },
    ]
    const libraryDefault = {
      filters: [
        {
          id: 'd1',
          scope: 'books',
          name: 'Explicit only',
          is_default: true,
          state: { sort: 'title', order: 'asc', filters: { explicit: true } },
        },
      ],
    }
    mockGet.mockImplementation(
      shelfGet({ ...WAR, books } as typeof ALPHA, books as typeof ALPHA_BOOKS, (url) =>
        Promise.resolve(url === '/saved-filters?scope=books' ? libraryDefault : { filters: [] })
      )
    )
    renderBoth('/library/system/sys-w')
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/armory/system/sys-w')
    )
    expect(await screen.findByText('Clean Codex')).toBeInTheDocument()
    expect(screen.getByText('Spicy Codex')).toBeInTheDocument()
  })

  it('keeps the rest of the address when it moves', async () => {
    mockGet.mockImplementation(shelfGet(WAR, ALPHA_BOOKS, () => Promise.resolve({ filters: [] })))
    renderBoth('/library/system/sys-w/compendium/spells')
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent(
        '/armory/system/sys-w/compendium/spells'
      )
    )
  })

  it('leaves a system already in its own section where it is', async () => {
    renderAt('/library/system/sys-a')
    expect(await screen.findByText('Alpha Atlas')).toBeInTheDocument()
    expect(screen.getByTestId('location')).toHaveTextContent('/library/system/sys-a')
  })
})
