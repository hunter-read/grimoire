import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { render, screen, waitFor, fireEvent, within, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import SearchView from './SearchView'
import api from '../api'

type Fixture = Record<string, unknown>

const mockGet = vi.mocked(api.get) as unknown as Mock

// Result rows render thumbnails via the named `imageSources` export, so the
// mock has to provide it alongside the default client.
const mockCompendiumSearch = vi.fn<(...args: unknown[]) => Promise<unknown>>(() =>
  Promise.resolve({ results: [] })
)

vi.mock('../api', () => ({
  default: { get: vi.fn() },
  // Compendium entries (issue #835) are asked for beside the library search.
  compendium: { search: (...args: unknown[]) => mockCompendiumSearch(...args) },
  imageSources: {
    thumbUrl: (type: string, id: string) =>
      (
        ({
          book: `/api/books/${id}/thumbnail`,
          map: `/api/maps/${id}/thumbnail`,
          token: `/api/tokens/${id}/thumbnail`,
          audio: `/api/audio/${id}/artwork`,
        }) as Record<string, string>
      )[type] ?? null,
  },
}))

const openingPageUrls = vi.fn<(...args: unknown[]) => string[]>(() => ['/warm'])
const prefetchNow = vi.fn<(...args: unknown[]) => void>()
vi.mock('../components/reader/pagePrefetch', () => ({
  openingPageUrls: (...args: unknown[]) => openingPageUrls(...args),
  prefetchNow: (...args: unknown[]) => prefetchNow(...args),
}))

// Signed out unless a test sets a role: select mode is admin-only.
let role: string | null = null
vi.mock('../context/AuthContext', () => ({
  useAuth: () => (role ? { user: { role } } : null),
}))

vi.mock('../components/duplicates/MergeDialog', () => ({
  default: ({
    resourceType,
    ids,
    onDone,
  }: {
    resourceType: string
    ids: string[]
    onDone: (result: { action: string; keepId: string; removedIds: string[] }) => void
  }) => (
    <button onClick={() => onDone({ action: 'merged', keepId: ids[0], removedIds: ids.slice(1) })}>
      {`merge ${resourceType} ${ids.join(',')}`}
    </button>
  ),
}))

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return { ...actual, useNavigate: () => vi.fn() }
})

// Fake response helpers
function makeBookResult(overrides: Fixture = {}): Fixture {
  return {
    id: overrides.id ?? 'book-1',
    title: overrides.title ?? 'Test Book',
    game_system: overrides.game_system ?? 'D&D 5e',
    game_system_id: overrides.game_system_id ?? 'sys-1',
    category: 'core',
    page_number: overrides.page_number ?? 1,
    snippet: overrides.snippet ?? 'A <mark>fireball</mark> spell.',
    ...overrides,
  }
}

function makeResponse(
  books: Fixture[] = [],
  maps: Fixture[] = [],
  tokens: Fixture[] = [],
  audio: Fixture[] = [],
  bookMatches: Fixture[] = []
) {
  return {
    query: 'fireball',
    total: books.length + maps.length + tokens.length + audio.length + bookMatches.length,
    results: books,
    book_matches: bookMatches,
    maps,
    tokens,
    audio,
    fields: [],
  }
}

function makeBookMatch(overrides: Fixture = {}): Fixture {
  return {
    id: 'match-1',
    title: 'Avatar Legends Core Rulebook',
    game_system: 'PbtA',
    game_system_id: 'sys-1',
    category: 'core',
    authors: ['Magpie Games'],
    publisher: 'Magpie Games',
    year: 2022,
    page_count: 280,
    has_thumbnail: false,
    tags: [],
    ...overrides,
  }
}

describe('SearchView result count', () => {
  it('counts 3D models too', async () => {
    mockGet.mockResolvedValue({
      ...makeResponse([], [{ id: 'm1', filename: 'keep.png', relative_path: 'keep.png' }]),
      models: [{ id: 'x1', filename: 'dragon.stl', relative_path: 'dragon.stl' }],
    })
    renderView()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'fireball' } })
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(/^2 results/))
  })
})

// One response, whatever is typed: the rule itself is the server's.
describe('SearchView common words', () => {
  it.each([[[]], [[makeBookMatch()]]])('explains why no pages were searched', async (matches) => {
    mockGet.mockResolvedValue({
      ...makeResponse([], [], [], [], matches),
      common_words_only: true,
    })
    renderView()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'the' } })
    const note = 'Common words are only matched in titles. Use quotes to search page text.'
    expect(await screen.findByText(note)).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(note)
    expect(screen.queryByText(/make sure your books are indexed/)).toBeNull()
  })
})

function renderView() {
  return render(
    <MemoryRouter>
      <SearchView />
    </MemoryRouter>
  )
}

describe('SearchView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    role = null
  })

  it('lets an admin merge two copies found by one search, then searches again', async () => {
    role = 'admin'
    mockGet.mockResolvedValue(
      makeResponse(
        [makeBookResult({ id: 'b2', title: 'Dungeon Guide (1)' })],
        [],
        [],
        [],
        [makeBookMatch({ id: 'b1', title: 'Dungeon Guide' })]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')
    await userEvent.click(await screen.findByRole('button', { name: 'Select' }))
    await userEvent.click(screen.getByRole('button', { name: 'Select Dungeon Guide' }))
    await userEvent.click(screen.getByRole('button', { name: 'Select Dungeon Guide (1)' }))
    await userEvent.click(screen.getByRole('button', { name: /Merge/ }))

    mockGet.mockClear()
    await userEvent.click(screen.getByRole('button', { name: 'merge book b1,b2' }))
    // The merged copy is gone server-side, so the results are fetched again.
    await waitFor(() => expect(api.get).toHaveBeenCalled())
  })

  it('offers no select mode to anyone but an admin', async () => {
    role = 'gm'
    mockGet.mockResolvedValue(makeResponse([makeBookResult()]))
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')
    await screen.findByText('Test Book')
    expect(screen.queryByRole('button', { name: 'Select' })).not.toBeInTheDocument()
  })

  it('shows empty hint when no query has been entered', () => {
    renderView()
    expect(screen.getByText(/search through every page/i)).toBeInTheDocument()
  })

  it('shows book results grouped by book after a search', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'Player Handbook', page_number: 10 }),
        makeBookResult({ id: 'b1', title: 'Player Handbook', page_number: 22 }),
        makeBookResult({ id: 'b2', title: 'Dungeon Guide', page_number: 5 }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('Player Handbook')).toBeInTheDocument())
    expect(screen.getByText('Dungeon Guide')).toBeInTheDocument()
    // Two distinct book group headers, not three separate cards
    expect(screen.getAllByText(/player handbook/i)).toHaveLength(1)
  })

  // Issue #640: a page hit warms the reader's page image when it is about to
  // be opened, which takes the book's content token and format from the hit.
  it('warms a page hit with its book’s token and format', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({
          id: 'b1',
          title: 'Player Handbook',
          page_number: 22,
          content_token: 'tok',
          mime_type: 'application/pdf',
          page_count: 300,
        }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')
    const hit = await screen.findByRole('link', { name: /22/ })
    fireEvent.pointerDown(hit, { pointerType: 'mouse' })
    expect(openingPageUrls).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'b1',
        content_token: 'tok',
        mime_type: 'application/pdf',
        page_count: 300,
      }),
      22
    )
    expect(prefetchNow).toHaveBeenCalledWith(['/warm'])
  })

  it('shows page count badge on each book group', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'Big Book', page_number: 1 }),
        makeBookResult({ id: 'b1', title: 'Big Book', page_number: 2 }),
        makeBookResult({ id: 'b1', title: 'Big Book', page_number: 3 }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('Big Book')).toBeInTheDocument())
    // The count badge "3 pages" should be present
    expect(screen.getByText(/3 page/i)).toBeInTheDocument()
  })

  it('book groups start expanded and clicking collapses then re-expands page snippets', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({
          id: 'b1',
          title: 'Spell Guide',
          page_number: 7,
          snippet: 'fireball text',
        }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('Spell Guide')).toBeInTheDocument())
    // Snippets are visible immediately (groups start expanded)
    expect(screen.getByText('fireball text')).toBeInTheDocument()
    // Click to collapse
    await userEvent.click(screen.getByText('Spell Guide'))
    expect(screen.queryByText('fireball text')).not.toBeInTheDocument()
    // Click to re-expand
    await userEvent.click(screen.getByText('Spell Guide'))
    expect(screen.getByText('fireball text')).toBeInTheDocument()
  })

  it('shows the system filter dropdown when results span multiple systems', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'PHB', game_system: 'D&D 5e', game_system_id: 'sys-1' }),
        makeBookResult({
          id: 'b2',
          title: 'Core Rules',
          game_system: 'Pathfinder',
          game_system_id: 'sys-2',
        }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
    expect(screen.getByRole('combobox', { name: /game system/i })).toBeInTheDocument()
  })

  it('does not show system filter when all results share one system', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'PHB', game_system_id: 'sys-1' }),
        makeBookResult({ id: 'b2', title: 'DMG', game_system_id: 'sys-1' }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())
    expect(screen.queryByRole('combobox', { name: /game system/i })).not.toBeInTheDocument()
  })

  it('system filter hides books from other systems', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'PHB', game_system: 'D&D 5e', game_system_id: 'sys-1' }),
        makeBookResult({
          id: 'b2',
          title: 'Core Rules',
          game_system: 'Pathfinder',
          game_system_id: 'sys-2',
        }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('PHB')).toBeInTheDocument())

    const select = screen.getByRole('combobox', { name: /game system/i })
    await userEvent.selectOptions(select, 'sys-1')

    expect(screen.getByText('PHB')).toBeInTheDocument()
    expect(screen.queryByText('Core Rules')).not.toBeInTheDocument()
  })

  it('shows the sort control when there are book results', async () => {
    mockGet.mockResolvedValue(makeResponse([makeBookResult({ id: 'b1', title: 'Alpha Book' })]))
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('Alpha Book')).toBeInTheDocument())
    expect(screen.getByRole('combobox', { name: /sort/i })).toBeInTheDocument()
  })

  it('sort by title orders book groups alphabetically', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'Zephyr Manual' }),
        makeBookResult({ id: 'b2', title: 'Alpha Guide' }),
      ])
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    await waitFor(() => expect(screen.getByText('Zephyr Manual')).toBeInTheDocument())

    const sortSelect = screen.getByRole('combobox', { name: /sort/i })
    await userEvent.selectOptions(sortSelect, 'title')

    const titles = screen.getAllByText(/zephyr manual|alpha guide/i).map((el) => el.textContent)
    expect(titles.indexOf('Alpha Guide')).toBeLessThan(titles.indexOf('Zephyr Manual'))
  })

  it('shows no results message when search returns empty', async () => {
    mockGet.mockResolvedValue(makeResponse())
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'xyzabc')

    await waitFor(() => expect(screen.getByText(/no results found/i)).toBeInTheDocument())
  })

  it('shows map results in a separate section', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [{ id: 'm1', filename: 'dungeon.png', relative_path: 'maps/dungeon.png', tags: [] }]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'du')

    await waitFor(() => expect(screen.getByText('dungeon.png')).toBeInTheDocument())
    // The section header button contains the "Maps" label
    expect(screen.getByRole('button', { name: /maps/i })).toBeInTheDocument()
  })

  it('shows token results in a separate section', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [],
        [{ id: 't1', filename: 'goblin.png', relative_path: 'tokens/goblin.png', tags: [] }]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'go')

    await waitFor(() => expect(screen.getByText('goblin.png')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: /tokens/i })).toBeInTheDocument()
  })

  it('shows audio results in a separate section (title preferred)', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [],
        [],
        [
          {
            id: 'a1',
            filename: 'track.mp3',
            relative_path: 'audio/Ambient/track.mp3',
            title: 'Mystic Drone',
            tags: ['ambient'],
          },
        ]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'my')

    await waitFor(() => expect(screen.getByText('Mystic Drone')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: /audio/i })).toBeInTheDocument()
  })

  it('audio result falls back to filename when title is empty', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [],
        [],
        [
          {
            id: 'a2',
            filename: 'noname.mp3',
            relative_path: 'audio/noname.mp3',
            title: '',
            tags: [],
          },
        ]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'no')
    await waitFor(() => expect(screen.getByText('noname.mp3')).toBeInTheDocument())
  })

  it('collapses the audio section when its header is clicked', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [],
        [],
        [{ id: 'a1', filename: 't.mp3', relative_path: 'audio/t.mp3', title: 'Drone', tags: [] }]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'dr')
    await waitFor(() => expect(screen.getByText('Drone')).toBeInTheDocument())
    await userEvent.click(screen.getByRole('button', { name: /audio/i }))
    expect(screen.queryByText('Drone')).not.toBeInTheDocument()
  })

  it('navigates when an audio result is clicked', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [],
        [],
        [{ id: 'a1', filename: 't.mp3', relative_path: 'audio/t.mp3', title: 'Drone', tags: [] }]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'dr')
    await waitFor(() => screen.getByText('Drone'))
    // Clicking the result card runs the navigate handler without throwing.
    await userEvent.click(screen.getByText('Drone'))
  })

  it('navigates when a map result is clicked', async () => {
    mockGet.mockResolvedValue(
      makeResponse(
        [],
        [{ id: 'm1', filename: 'cave.png', relative_path: 'maps/cave.png', tags: [] }]
      )
    )
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'ca')
    await waitFor(() => screen.getByText('cave.png'))
    await userEvent.click(screen.getByText('cave.png'))
  })

  it('does not fire a search for a single character query', async () => {
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'x')
    // Should not call api.get (min query length is 2)
    expect(api.get).not.toHaveBeenCalled()
  })
})

describe('SearchView — URL query param persistence', () => {
  beforeEach(() => vi.clearAllMocks())

  it('pre-fills the input from ?q= on mount', () => {
    render(
      <MemoryRouter initialEntries={['/search?q=fireball']}>
        <SearchView />
      </MemoryRouter>
    )
    expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('fireball')
  })

  it('runs the search immediately on mount when ?q= is present', async () => {
    mockGet.mockResolvedValue(makeResponse([makeBookResult({ title: 'Spell Guide' })]))
    render(
      <MemoryRouter initialEntries={['/search?q=fireball']}>
        <SearchView />
      </MemoryRouter>
    )
    await waitFor(() => expect(screen.getByText('Spell Guide')).toBeInTheDocument())
    expect(api.get).toHaveBeenCalledWith(expect.stringContaining('q=fireball'))
  })

  it('does not run a search on mount when ?q= is absent', () => {
    renderView()
    expect(api.get).not.toHaveBeenCalled()
  })

  it('does not run a search on mount when ?q= is a single character', () => {
    render(
      <MemoryRouter initialEntries={['/search?q=x']}>
        <SearchView />
      </MemoryRouter>
    )
    expect(api.get).not.toHaveBeenCalled()
  })

  // --- Field-scoped search and pinned title matches (issue #343) ---

  describe('book title matches', () => {
    it('pins a title match above the page hits', async () => {
      mockGet.mockResolvedValue(
        makeResponse(
          [makeBookResult({ id: 'page-book', title: 'Monster Manual' })],
          [],
          [],
          [],
          [makeBookMatch()]
        )
      )
      render(
        <MemoryRouter initialEntries={['/search?q=avatar']}>
          <SearchView />
        </MemoryRouter>
      )
      await waitFor(() =>
        expect(screen.getByText('Avatar Legends Core Rulebook')).toBeInTheDocument()
      )
      // The pinned match renders before the page-hit group in document order.
      const pinned = screen.getByText('Avatar Legends Core Rulebook')
      const grouped = screen.getByText('Monster Manual')
      expect(pinned.compareDocumentPosition(grouped)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    })

    it('links a title match straight to the book', async () => {
      mockGet.mockResolvedValue(makeResponse([], [], [], [], [makeBookMatch()]))
      render(
        <MemoryRouter initialEntries={['/search?q=avatar']}>
          <SearchView />
        </MemoryRouter>
      )
      await waitFor(() =>
        expect(
          screen.getByRole('link', { name: 'Avatar Legends Core Rulebook' })
        ).toBeInTheDocument()
      )
      expect(
        screen.getByRole('link', { name: 'Avatar Legends Core Rulebook' }).getAttribute('href')
      ).toBe('/library/book/match-1')
    })

    it('shows the books section for a title match even with no page hits at all', async () => {
      mockGet.mockResolvedValue(makeResponse([], [], [], [], [makeBookMatch()]))
      render(
        <MemoryRouter initialEntries={['/search?q=title%3Aavatar']}>
          <SearchView />
        </MemoryRouter>
      )
      await waitFor(() =>
        expect(screen.getByText('Avatar Legends Core Rulebook')).toBeInTheDocument()
      )
      expect(screen.queryByText(/no results found/i)).toBeNull()
    })

    it('counts pinned matches in the result total', async () => {
      mockGet.mockResolvedValue(makeResponse([], [], [], [], [makeBookMatch()]))
      render(
        <MemoryRouter initialEntries={['/search?q=avatar']}>
          <SearchView />
        </MemoryRouter>
      )
      // Once on the page and once in the live status a screen reader hears.
      await waitFor(() => expect(screen.getAllByText(/1 result/i)).toHaveLength(2))
    })

    it('hides a pinned match that the system filter excludes', async () => {
      mockGet.mockResolvedValue(
        makeResponse(
          [
            makeBookResult({ id: 'p1', game_system_id: 'sys-1', game_system: 'PbtA' }),
            makeBookResult({ id: 'p2', game_system_id: 'sys-2', game_system: 'D&D 5e' }),
          ],
          [],
          [],
          [],
          [makeBookMatch({ game_system_id: 'sys-2' })]
        )
      )
      render(
        <MemoryRouter initialEntries={['/search?q=avatar']}>
          <SearchView />
        </MemoryRouter>
      )
      await waitFor(() =>
        expect(screen.getByText('Avatar Legends Core Rulebook')).toBeInTheDocument()
      )
      await userEvent.selectOptions(screen.getByLabelText(/game system/i), 'sys-1')
      expect(screen.queryByText('Avatar Legends Core Rulebook')).toBeNull()
    })
  })

  describe('search syntax help', () => {
    it('opens the help popover from the info button', async () => {
      renderView()
      await userEvent.click(screen.getByRole('button', { name: /search syntax help/i }))
      expect(screen.getByRole('dialog')).toBeInTheDocument()
    })

    it('runs the clicked example as a search and closes the popover', async () => {
      mockGet.mockResolvedValue(makeResponse())
      renderView()
      await userEvent.click(screen.getByRole('button', { name: /search syntax help/i }))
      await userEvent.click(screen.getByText('title:avatar'))

      expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('title:avatar')
      expect(screen.queryByRole('dialog')).toBeNull()
      await waitFor(() =>
        expect(api.get).toHaveBeenCalledWith(expect.stringContaining('title%3Aavatar'))
      )
    })

    it('toggles closed when the info button is pressed again', async () => {
      renderView()
      const info = screen.getByRole('button', { name: /search syntax help/i })
      await userEvent.click(info)
      expect(screen.getByRole('dialog')).toBeInTheDocument()
      await userEvent.click(info)
      expect(screen.queryByRole('dialog')).toBeNull()
    })
  })

  describe('result thumbnails', () => {
    it('shows a map thumbnail on its result row', async () => {
      mockGet.mockResolvedValue(
        makeResponse(
          [],
          [
            {
              id: 'm1',
              filename: 'tavern.jpg',
              relative_path: 'maps/tavern.jpg',
              tags: [],
              has_thumbnail: true,
            },
          ]
        )
      )
      const { container } = render(
        <MemoryRouter initialEntries={['/search?q=tavern']}>
          <SearchView />
        </MemoryRouter>
      )
      await waitFor(() => expect(screen.getByText('tavern.jpg')).toBeInTheDocument())
      expect(container.querySelector('img')?.getAttribute('src')).toContain('/maps/m1/thumbnail')
    })
  })
})

describe('SearchView — long result lists start collapsed', () => {
  beforeEach(() => vi.clearAllMocks())

  // 28 page hits across two books, plus a map: past the threshold, two sections.
  const longResponse = () =>
    makeResponse(
      [
        ...Array.from({ length: 14 }, (_, i) =>
          makeBookResult({ id: 'b1', title: 'Spell Guide', page_number: i, snippet: `spell ${i}` })
        ),
        ...Array.from({ length: 14 }, (_, i) =>
          makeBookResult({ id: 'b2', title: 'Monster Book', page_number: i, snippet: `beast ${i}` })
        ),
      ],
      [{ id: 'm1', filename: 'Fire Cave.png', relative_path: 'maps/fire.png', tags: [] }]
    )

  it('collapses the sections, then the book groups inside them', async () => {
    mockGet.mockResolvedValue(longResponse())
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    const booksHeader = await screen.findByRole('button', { name: /books/i })
    expect(screen.queryByText('Spell Guide')).not.toBeInTheDocument()
    expect(screen.queryByText('Fire Cave.png')).not.toBeInTheDocument()

    // Opening Books shows the book groups, themselves collapsed to their titles.
    await userEvent.click(booksHeader)
    expect(screen.getByText('Spell Guide')).toBeInTheDocument()
    expect(screen.queryByText('spell 0')).not.toBeInTheDocument()

    await userEvent.click(screen.getByText('Spell Guide'))
    expect(screen.getByText('spell 0')).toBeInTheDocument()
    expect(screen.queryByText('beast 0')).not.toBeInTheDocument()
  })

  it('leaves a single long section open', async () => {
    const response = longResponse()
    response.maps = []
    mockGet.mockResolvedValue(response)
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fi')

    // Books is the only section, so it stays open; its two book groups collapse.
    expect(await screen.findByText('Spell Guide')).toBeInTheDocument()
    expect(screen.queryByText('spell 0')).not.toBeInTheDocument()
  })
})

describe('SearchView - screen readers', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('names the page and marks the search landmark', () => {
    renderView()
    expect(screen.getByRole('heading', { level: 1, name: /search/i })).toBeInTheDocument()
    expect(within(screen.getByRole('search')).getByRole('textbox')).toBeInTheDocument()
    expect(document.title).toBe('Search - Grimoire')
  })

  it('says a search is running, then what it found, and heads each section', async () => {
    let resolve: (v: unknown) => void = () => {}
    mockGet.mockReturnValue(new Promise((r) => (resolve = r)))
    render(
      <MemoryRouter initialEntries={['/search?q=avatar']}>
        <SearchView />
      </MemoryRouter>
    )
    expect(screen.getAllByRole('status').some((s) => s.textContent === 'Searching…')).toBe(true)
    await act(async () => resolve(makeResponse([], [], [], [], [makeBookMatch()])))
    expect(screen.getAllByRole('status').some((s) => /1 result/i.test(s.textContent ?? ''))).toBe(
      true
    )
    const books = screen.getByRole('button', { name: /books/i, expanded: true })
    expect(books.closest('h2')).not.toBeNull()
    expect(screen.getAllByRole('listitem').length).toBeGreaterThan(0)
  })
})

describe('SearchView - compendium', () => {
  const hit = (systems: { id: string; name: string }[], overrides = {}) => ({
    entry_id: 'fireball',
    source: 'srd',
    name: 'Fireball',
    content_type: 'spell',
    data: {},
    display: 'Evocation 3',
    ruleset: false,
    origin: 'srd-pack',
    schema_id: 'dnd',
    type_label: 'Spell',
    systems,
    ...overrides,
  })

  beforeEach(() => {
    mockCompendiumSearch.mockReset()
  })

  it('lists compendium entries in their own section', async () => {
    mockGet.mockResolvedValue(makeResponse())
    mockCompendiumSearch.mockResolvedValue({
      results: [hit([{ id: 'sys-1', name: 'D&D 5e' }])],
    })
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fire')
    const section = await screen.findByRole('button', { name: /Compendium/ })
    expect(section).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('link', { name: /Fireball/ })).toHaveAttribute(
      'href',
      '/library/system/sys-1/compendium/spell/fireball?origin=srd-pack'
    )
    expect(mockCompendiumSearch).toHaveBeenLastCalledWith('fire')
    expect(screen.queryByText(/no results/i)).toBeNull()
    await userEvent.click(section)
    expect(screen.queryByRole('link', { name: /Fireball/ })).toBeNull()
  })

  it('narrows compendium entries by the system filter and opens them there', async () => {
    mockGet.mockResolvedValue(
      makeResponse([
        makeBookResult({ id: 'b1', title: 'PHB', game_system: 'D&D 5e', game_system_id: 'sys-1' }),
      ])
    )
    mockCompendiumSearch.mockResolvedValue({
      results: [
        hit([
          { id: 'sys-1', name: 'D&D 5e' },
          { id: 'sys-2', name: 'D&D 2024' },
        ]),
        hit([{ id: 'sys-1', name: 'D&D 5e' }], { entry_id: 'prone', name: 'Prone' }),
      ],
    })
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fire')
    await screen.findByRole('link', { name: /Prone/ })
    // The compendium's systems are offered in the filter beside the books'.
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /game system/i }), 'sys-2')
    expect(screen.queryByRole('link', { name: /Prone/ })).toBeNull()
    expect(screen.getByRole('link', { name: /Fireball/ })).toHaveAttribute(
      'href',
      '/library/system/sys-2/compendium/spell/fireball?origin=srd-pack'
    )
  })

  it('carries on without the compendium when it fails', async () => {
    mockGet.mockResolvedValue(makeResponse([makeBookResult({ id: 'b1', title: 'PHB' })]))
    mockCompendiumSearch.mockImplementation(() => Promise.reject(new Error('offline')))
    renderView()
    await userEvent.type(screen.getByRole('textbox'), 'fire')
    expect(await screen.findByText('PHB')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Compendium/ })).toBeNull()
  })

  // A query on a common word can take seconds, a field search milliseconds, so
  // an older search often answers after the one typed in its place.
  describe('an older search answering after a newer one', () => {
    const deferred = () => {
      let resolve!: (value: unknown) => void
      let reject!: (reason: unknown) => void
      const promise = new Promise((res, rej) => {
        resolve = res
        reject = rej
      })
      return { promise, resolve, reject }
    }
    const answer = (query: string, title: string) => ({
      ...makeResponse([makeBookResult({ id: title, title })]),
      query,
    })
    // Type into the box and wait for the debounced request to go out.
    const search = async (value: string, calls: number) => {
      fireEvent.change(screen.getByRole('textbox'), { target: { value } })
      await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(calls))
    }
    // The page's own live region; a spinner is a status too while it shows.
    const status = () => document.querySelector<HTMLElement>('div.sr-only[role="status"]')!

    beforeEach(() => {
      mockCompendiumSearch.mockResolvedValue({ results: [] })
    })

    it('keeps the newer results and their count', async () => {
      const older = deferred()
      const newer = deferred()
      mockGet.mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise)
      renderView()
      await search('the attack', 1)
      await search('title:strahd', 2)
      await act(async () => newer.resolve(answer('title:strahd', 'Curse of Strahd')))
      expect(await screen.findByText('Curse of Strahd')).toBeInTheDocument()
      await act(async () => older.resolve(answer('the attack', 'Attack Manual')))
      expect(screen.queryByText('Attack Manual')).not.toBeInTheDocument()
      expect(screen.getByText('Curse of Strahd')).toBeInTheDocument()
      expect(status()).toHaveTextContent('1 result for "title:strahd"')
    })

    it('leaves the page empty, with no spinner, when the box is cleared', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise)
      renderView()
      await search('the attack', 1)
      expect(status()).toHaveTextContent('Searching…')
      fireEvent.change(screen.getByRole('textbox'), { target: { value: '' } })
      await waitFor(() => expect(status()).toHaveTextContent(''))
      await act(async () => older.resolve(answer('the attack', 'Attack Manual')))
      expect(screen.queryByText('Attack Manual')).not.toBeInTheDocument()
      expect(status()).toHaveTextContent('')
    })

    it('drops an answer landing in the moment after the box is emptied', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise)
      renderView()
      await search('the attack', 1)
      // Emptied, and the old answer lands at once - before any debounce ran.
      fireEvent.change(screen.getByRole('textbox'), { target: { value: '' } })
      await act(async () => older.resolve(answer('the attack', 'Attack Manual')))
      expect(screen.queryByText('Attack Manual')).not.toBeInTheDocument()
      expect(status()).toHaveTextContent('')
    })

    it('keeps the spinner of a newer search when an older one fails', async () => {
      const older = deferred()
      mockGet.mockReturnValueOnce(older.promise).mockReturnValueOnce(new Promise(() => {}))
      renderView()
      await search('the attack', 1)
      await search('title:strahd', 2)
      await act(async () => older.reject(new Error('timed out')))
      expect(status()).toHaveTextContent('Searching…')
    })
  })
})
