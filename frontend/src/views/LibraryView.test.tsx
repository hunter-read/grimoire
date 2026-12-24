import { describe, it, expect, vi, beforeEach, onTestFinished, type Mock } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import LibraryView, { type LibraryViewProps } from './LibraryView'
import api, { bulk } from '../api'
import { resetVirtualizer, rowsFrom, scrolledTo, showRows } from '../test/virtualizerMock'
import { forgetSystems } from '../utils/systemsListCache'
import { clearRowSnapshots } from '../components/media/VirtualGridRows'

type Fixture = Record<string, unknown>

const mockGet = vi.mocked(api.get) as unknown as Mock

// jsdom lays nothing out, so the real virtualizer would mount no cards. This one
// mounts every row unless a test narrows the window (see virtualizerMock).
vi.mock('@tanstack/react-virtual', () => import('../test/virtualizerMock'))

vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    patch: vi.fn(() => Promise.resolve({})),
    post: vi.fn(() => Promise.resolve({})),
    delete: vi.fn(() => Promise.resolve({})),
  },
  bulk: {
    addTags: vi.fn(() => Promise.resolve({ updated: [], errors: [], tags: {} })),
    update: vi.fn(() => Promise.resolve({ updated: [], errors: [] })),
    setFolderTags: vi.fn(() => Promise.resolve({ folders: [] })),
    readSystems: vi.fn(),
  },
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
  mediaUrl: (path: string) => `http://localhost${path}`,
}))

// Open the shared filter modal (favourites/tags/genre live there now).
const openFilters = () => userEvent.click(screen.getByRole('button', { name: 'Filters' }))

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return { ...actual, useNavigate: () => mockNavigate }
})

let mockUserPrefs: Fixture = { cardSize: 'comfortable', librarySort: 'az' }
vi.mock('../hooks/useUserPrefs', () => ({
  getUserPrefs: () => mockUserPrefs,
  saveUserPref: (key: string, value: unknown) => {
    mockUserPrefs = { ...mockUserPrefs, [key]: value }
  },
}))

let mockRecentBooks: Fixture[] = []
const mockRemoveRecentBook = vi.fn()
vi.mock('../hooks/useBookPrefs', () => ({
  getRecentBooks: () => mockRecentBooks,
  getBookPrefs: () => ({}),
  removeRecentBook: (id: string) => mockRemoveRecentBook(id),
}))

// Favorites context — default: nothing is a favorite
const mockIsFavorite = vi.fn<(type: string, id: string) => boolean>(() => false)
vi.mock('../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: mockIsFavorite, toggleFavorite: vi.fn() }),
}))

// Auth context — default: an admin (so bulk-edit controls are available)
let mockUser: { role: string } = { role: 'admin' }
vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: mockUser }),
}))

vi.mock('../components/FavoriteButton', () => ({
  default: ({ type, id }: { type: string; id: string }) => (
    <button data-testid={`fav-${type}-${id}`}>fav</button>
  ),
}))

function makeSystem(overrides: Fixture = {}): Fixture {
  const id = (overrides.id as string | undefined) ?? `sys-${Math.random().toString(36).slice(2)}`
  return {
    id,
    name: overrides.name ?? 'Test System',
    slug: id,
    book_count: 3,
    is_system_agnostic: false,
    cover_book_id: null,
    description: '',
    publishers: [],
    tags: [],
    is_explicit: false,
    ...overrides,
  }
}

function renderView(props: LibraryViewProps = {}) {
  return render(
    <MemoryRouter>
      <LibraryView {...props} />
    </MemoryRouter>
  )
}

describe('LibraryView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // Bulk edit reads the selection whole. By default it answers with the rows
    // the listing was served, whatever the test served; a test of a cut
    // description serves the whole ones itself.
    vi.mocked(bulk.readSystems).mockImplementation(async (ids: string[]) => {
      const call = mockGet.mock.calls.findIndex(([url]) => String(url).startsWith('/systems?'))
      const listed = call < 0 ? [] : ((await mockGet.mock.results[call].value) as Fixture[])
      return listed.filter((s) => ids.includes(s.id as string)) as never
    })
    resetVirtualizer()
    clearRowSnapshots()
    forgetSystems()
    mockIsFavorite.mockReturnValue(false)
    sessionStorage.clear()
    mockUserPrefs = { cardSize: 'comfortable', librarySort: 'az' }
    mockRecentBooks = []
    mockUser = { role: 'admin' }
  })

  it('renders system cards after loading', async () => {
    mockGet.mockResolvedValue([makeSystem({ name: 'D&D 5e' })])
    renderView()
    await waitFor(() => expect(screen.getByText('D&D 5e')).toBeInTheDocument())
  })

  it('shows an error with a retry, not a spinner, when the library fails to load', async () => {
    let systemsResponse: Promise<unknown> = Promise.reject(new Error('offline'))
    mockGet.mockImplementation((url: string) =>
      url.startsWith('/systems?') ? systemsResponse : Promise.resolve([])
    )
    renderView()
    expect(await screen.findByRole('alert')).toHaveTextContent('This could not be loaded.')

    systemsResponse = Promise.resolve([makeSystem({ name: 'Retried System' })])
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Retried System')).toBeInTheDocument()
  })

  it('shows a spinner while loading', () => {
    mockGet.mockReturnValue(new Promise(() => {}))
    renderView()
    expect(document.querySelector('svg')).toBeInTheDocument()
  })

  it('shows the favorites filter toggle in the filter modal', async () => {
    mockGet.mockResolvedValue([makeSystem()])
    renderView()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Filters' })).toBeInTheDocument())
    await openFilters()
    expect(screen.getByRole('checkbox', { name: /Favorites/ })).toBeInTheDocument()
  })

  it('favorites toggle hides non-favorite systems', async () => {
    mockGet.mockResolvedValue([
      makeSystem({ id: 'sys-fav', name: 'Favorite System' }),
      makeSystem({ id: 'sys-other', name: 'Other System' }),
    ])
    mockIsFavorite.mockImplementation(
      (type: string, id: string) => type === 'system' && id === 'sys-fav'
    )

    renderView()
    await waitFor(() => expect(screen.getByText('Favorite System')).toBeInTheDocument())

    await openFilters()
    await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))

    expect(screen.getByText('Favorite System')).toBeInTheDocument()
    expect(screen.queryByText('Other System')).not.toBeInTheDocument()
  })

  it('toggling favorites off restores all systems', async () => {
    mockGet.mockResolvedValue([
      makeSystem({ id: 'sys-fav', name: 'Favorite System' }),
      makeSystem({ id: 'sys-other', name: 'Other System' }),
    ])
    mockIsFavorite.mockImplementation(
      (type: string, id: string) => type === 'system' && id === 'sys-fav'
    )

    renderView()
    await waitFor(() => expect(screen.getByText('Other System')).toBeInTheDocument())

    await openFilters()
    const toggle = screen.getByRole('checkbox', { name: /Favorites/ })
    await userEvent.click(toggle)
    expect(screen.queryByText('Other System')).not.toBeInTheDocument()

    await userEvent.click(toggle)
    expect(screen.getByText('Other System')).toBeInTheDocument()
  })

  it('view-mode toggle cycles card → compact → list → card', async () => {
    sessionStorage.clear()
    mockGet.mockResolvedValue([makeSystem()])
    renderView()
    await waitFor(() => expect(screen.getByText('Test System')).toBeInTheDocument())

    // Starts on Cards (the persisted default from the mocked prefs). The toggle
    // is icon-only; the current mode is exposed via its accessible name.
    const toggle = screen.getByRole('button', { name: /change view/i })
    expect(toggle).toHaveAccessibleName(/cards/i)

    await userEvent.click(toggle)
    expect(toggle).toHaveAccessibleName(/compact/i)

    await userEvent.click(toggle)
    expect(toggle).toHaveAccessibleName(/list/i)
    // The system still renders in list mode.
    expect(screen.getByText('Test System')).toBeInTheDocument()

    await userEvent.click(toggle)
    expect(toggle).toHaveAccessibleName(/cards/i)
  })

  it('renders the favorite button on system cards in compact mode', async () => {
    sessionStorage.clear()
    mockGet.mockResolvedValue([makeSystem({ id: 'sys-1', name: 'Test System' })])
    renderView()
    await waitFor(() => expect(screen.getByText('Test System')).toBeInTheDocument())

    // Switch to compact mode.
    await userEvent.click(screen.getByRole('button', { name: /change view/i }))

    expect(screen.getByTestId('fav-system-sys-1')).toBeInTheDocument()
  })

  it('view-mode override is stored in sessionStorage, not user prefs', async () => {
    sessionStorage.clear()
    mockGet.mockResolvedValue([makeSystem()])
    renderView()
    await waitFor(() => expect(screen.getByText('Test System')).toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: /change view/i }))

    expect(sessionStorage.getItem('grimoire:view-mode:system')).toBe('compact')
    // The persisted user-prefs store is never written by the toggle.
    expect(localStorage.getItem('grimoire:user-prefs')).toBeNull()
  })

  it('shows empty hint when favorites filter is on but nothing is favorited', async () => {
    mockGet.mockResolvedValue([makeSystem({ name: 'Unfavorited System' })])
    mockIsFavorite.mockReturnValue(false)

    renderView()
    await waitFor(() => expect(screen.getByText('Unfavorited System')).toBeInTheDocument())

    await openFilters()
    await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))

    expect(screen.queryByText('Unfavorited System')).not.toBeInTheDocument()
    expect(screen.getByText(/no favorites here yet/i)).toBeInTheDocument()
  })

  describe('tag filtering', () => {
    // Tags are a grouped AND/OR expression inside the filter modal: each row is
    // one group with its own searchable multiselect. Open the modal, then the
    // group's dropdown, to reach the checkboxes.
    const openTagGroup = async (n = 1) => {
      await userEvent.click(screen.getByRole('button', { name: `Group ${n} tags` }))
    }
    const openTags = async () => {
      await openFilters()
      await openTagGroup()
    }

    it('lists every tag present across systems in the Tags dropdown', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Alpha', tags: ['osr', 'fantasy'] }),
        makeSystem({ id: 's2', name: 'Beta', tags: ['pbta'] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      await openTags()
      expect(screen.getByRole('checkbox', { name: /^osr$/i })).toBeInTheDocument()
      expect(screen.getByRole('checkbox', { name: /^fantasy$/i })).toBeInTheDocument()
      expect(screen.getByRole('checkbox', { name: /^pbta$/i })).toBeInTheDocument()
    })

    it('filters systems to those carrying a selected tag', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'OSR System', tags: ['osr'] }),
        makeSystem({ id: 's2', name: 'PbtA System', tags: ['pbta'] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('OSR System')).toBeInTheDocument())

      await openTags()
      await userEvent.click(screen.getByRole('checkbox', { name: /^osr$/i }))

      expect(screen.getByText('OSR System')).toBeInTheDocument()
      expect(screen.queryByText('PbtA System')).not.toBeInTheDocument()
    })

    it('ORs tags selected within one group', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Both System', tags: ['osr', 'grim'] }),
        makeSystem({ id: 's2', name: 'OSR Only', tags: ['osr'] }),
        makeSystem({ id: 's3', name: 'Neither', tags: ['pbta'] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Both System')).toBeInTheDocument())

      await openTags()
      await userEvent.click(screen.getByRole('checkbox', { name: /^osr$/i }))
      await userEvent.click(screen.getByRole('checkbox', { name: /^grim$/i }))

      // Same group = alternatives, so either tag is enough.
      expect(screen.getByText('Both System')).toBeInTheDocument()
      expect(screen.getByText('OSR Only')).toBeInTheDocument()
      expect(screen.queryByText('Neither')).not.toBeInTheDocument()
    })

    it('ANDs tags across separate groups', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Both System', tags: ['osr', 'grim'] }),
        makeSystem({ id: 's2', name: 'OSR Only', tags: ['osr'] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Both System')).toBeInTheDocument())

      await openTags()
      await userEvent.click(screen.getByRole('checkbox', { name: /^osr$/i }))
      await userEvent.click(screen.getByRole('button', { name: 'Add group' }))
      await openTagGroup(2)
      await userEvent.click(screen.getByRole('checkbox', { name: /^grim$/i }))

      // Only the system carrying BOTH tags survives.
      expect(screen.getByText('Both System')).toBeInTheDocument()
      expect(screen.queryByText('OSR Only')).not.toBeInTheDocument()
    })

    it('excludes a tag with a "none of" group', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Grim System', tags: ['osr', 'grim'] }),
        makeSystem({ id: 's2', name: 'OSR Only', tags: ['osr'] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Grim System')).toBeInTheDocument())

      await openFilters()
      await userEvent.selectOptions(
        screen.getByRole('combobox', { name: 'Group 1 match mode' }),
        'exclude'
      )
      await openTagGroup()
      await userEvent.click(screen.getByRole('checkbox', { name: /^grim$/i }))

      expect(screen.getByText('OSR Only')).toBeInTheDocument()
      expect(screen.queryByText('Grim System')).not.toBeInTheDocument()
    })

    it('shows an empty-match message when the tag + favorites combo matches nothing', async () => {
      // Only the non-favorite system carries "osr"; with favorites on and the
      // osr tag selected, nothing matches.
      mockGet.mockResolvedValue([
        makeSystem({ id: 'fav', name: 'Fav System', tags: ['pbta'] }),
        makeSystem({ id: 'osr', name: 'OSR System', tags: ['osr'] }),
      ])
      mockIsFavorite.mockImplementation(
        (type: string, id: string) => type === 'system' && id === 'fav'
      )
      renderView()
      await waitFor(() => expect(screen.getByText('OSR System')).toBeInTheDocument())

      await openFilters()
      await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))
      await openTagGroup()
      await userEvent.click(screen.getByRole('checkbox', { name: /^osr$/i }))

      expect(screen.queryByText('OSR System')).not.toBeInTheDocument()
      expect(screen.getByText(/no systems match the selected tags/i)).toBeInTheDocument()
    })

    it('clicking a tag on a card navigates to the tags page (issue #235.7)', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Alpha', tags: ['osr'] }),
        makeSystem({ id: 's2', name: 'Beta', tags: ['pbta'] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      // Card tag chips are now real <Link> anchors to the tags page (not buttons).
      // Middle-click / ctrl-click opens in a new tab natively — no JS needed.
      const tagLink = screen.getByRole('link', { name: 'Osr' })
      expect(tagLink).toHaveAttribute('href', '/tags?tag=osr')
    })
  })

  describe('bulk actions', () => {
    it('only shows the Select button to admins and GMs', async () => {
      mockUser = { role: 'player' }
      mockGet.mockResolvedValue([makeSystem()])
      renderView()
      await waitFor(() => expect(screen.getByText('Test System')).toBeInTheDocument())
      expect(screen.queryByRole('button', { name: /select/i })).not.toBeInTheDocument()
    })

    it('enters bulk mode and applies tags to selected systems', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Alpha', tags: ['osr'] }),
        makeSystem({ id: 's2', name: 'Beta', tags: [] }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      await userEvent.click(screen.getByRole('button', { name: /select/i }))
      await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))

      const input = screen.getByLabelText(/tags to add/i)
      await userEvent.type(input, 'grim')
      await userEvent.click(screen.getByRole('button', { name: /add tags/i }))

      // Issue #270: one bulk request for the selection, not one PATCH per system.
      // The server merges the new tags onto each item's existing ones.
      await waitFor(() => expect(bulk.addTags).toHaveBeenCalledWith('system', ['s1'], ['grim']))
      expect(bulk.addTags).toHaveBeenCalledTimes(1)
      expect(api.patch).not.toHaveBeenCalled()
    })

    it('opens the bulk edit modal for the selected systems', async () => {
      mockGet.mockResolvedValue([makeSystem({ id: 's1', name: 'Alpha' })])
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      await userEvent.click(screen.getByRole('button', { name: /select/i }))
      await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))
      await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))

      expect(screen.getByRole('dialog')).toBeInTheDocument()
      expect(await screen.findByText(/edit 1 item/i)).toBeInTheDocument()
    })

    describe('reads the selection whole before editing it', () => {
      // The listing carries the first 400 characters; the real text is far longer.
      const WHOLE = 'A long history of the realm. '.repeat(50).trim()
      const CUT = `${WHOLE.slice(0, 400).trimEnd()}…`
      const listed = (id: string, name: string, description = CUT) =>
        makeSystem({ id, name, description })
      // The editor's form is open once its Save all button is.
      const openBulkEdit = async (names: string[]) => {
        await userEvent.click(screen.getByRole('button', { name: /select/i }))
        for (const name of names) {
          await userEvent.click(screen.getByRole('button', { name: `Select ${name}` }))
        }
        await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))
        return screen.findByText('Save all')
      }
      const sent = () => vi.mocked(bulk.update).mock.calls[0]?.[1] as Record<string, unknown>[]

      beforeEach(() => {
        vi.mocked(bulk.readSystems).mockImplementation(
          async (ids: string[]) =>
            ids.map((id) => ({ ...listed(id, id), description: WHOLE })) as never
        )
      })

      it('shows the whole description, and saves an edit to it whole', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha')])
        renderView()
        await screen.findByText('Alpha')
        await openBulkEdit(['Alpha'])
        expect(bulk.readSystems).toHaveBeenCalledWith(['s1'])
        const box = screen.getByLabelText('Description') as HTMLTextAreaElement
        expect(box.value).toBe(WHOLE)

        fireEvent.change(box, { target: { value: `${WHOLE} And then it ended.` } })
        fireEvent.click(screen.getByText('Save all'))
        await waitFor(() => expect(bulk.update).toHaveBeenCalledTimes(1))
        expect(sent()).toEqual([{ id: 's1', description: `${WHOLE} And then it ended.` }])
      })

      it('applies the whole description to every selected system', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha'), listed('s2', 'Beta', 'Short.')])
        vi.mocked(bulk.readSystems).mockImplementation(
          async () =>
            [
              { ...listed('s1', 'Alpha'), description: WHOLE },
              { ...listed('s2', 'Beta'), description: 'Short.' },
            ] as never
        )
        renderView()
        await screen.findByText('Alpha')
        await openBulkEdit(['Alpha', 'Beta'])
        fireEvent.click(screen.getByRole('button', { name: /^Apply to all \d+$/ }))
        fireEvent.click(screen.getByRole('checkbox', { name: 'Description' }))
        fireEvent.click(screen.getByRole('button', { name: 'Apply 1 field' }))
        fireEvent.click(screen.getByText('Save all'))
        await waitFor(() => expect(bulk.update).toHaveBeenCalledTimes(1))
        expect(sent()).toEqual([{ id: 's2', description: WHOLE }])
      })

      it('sends nothing when nothing was changed', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha')])
        renderView()
        await screen.findByText('Alpha')
        await openBulkEdit(['Alpha'])
        fireEvent.click(screen.getByText('Save all'))
        await waitFor(() => expect(screen.queryByText('Save all')).not.toBeInTheDocument())
        expect(bulk.update).not.toHaveBeenCalled()
      })

      it('offers nothing to save when the selection cannot be read', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha')])
        vi.mocked(bulk.readSystems)
          .mockRejectedValueOnce(new Error('offline'))
          .mockImplementation(
            async () => [{ ...listed('s1', 'Alpha'), description: WHOLE }] as never
          )
        renderView()
        await screen.findByText('Alpha')
        await userEvent.click(screen.getByRole('button', { name: /select/i }))
        await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))
        await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))
        // An error and a retry, never a form seeded from the cut rows.
        const retry = await screen.findByRole('button', { name: /retry|try again/i })
        expect(screen.queryByText('Save all')).not.toBeInTheDocument()
        expect(screen.queryByLabelText('Description')).not.toBeInTheDocument()
        await userEvent.click(retry)
        expect(await screen.findByText('Save all')).toBeInTheDocument()
        expect((screen.getByLabelText('Description') as HTMLTextAreaElement).value).toBe(WHOLE)
      })

      it('offers nothing to save when none of the selection comes back', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha')])
        vi.mocked(bulk.readSystems).mockResolvedValue([] as never)
        renderView()
        await screen.findByText('Alpha')
        await userEvent.click(screen.getByRole('button', { name: /select/i }))
        await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))
        await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))
        expect(await screen.findByRole('button', { name: /retry|try again/i })).toBeInTheDocument()
        expect(screen.queryByText('Save all')).not.toBeInTheDocument()
      })

      it('keeps focus in the dialog while it tries again', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha')])
        vi.mocked(bulk.readSystems)
          .mockRejectedValueOnce(new Error('offline'))
          .mockReturnValue(new Promise(() => {}) as never)
        renderView()
        await screen.findByText('Alpha')
        await userEvent.click(screen.getByRole('button', { name: /select/i }))
        await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))
        await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))
        await userEvent.click(await screen.findByRole('button', { name: /retry|try again/i }))
        // The retry button is gone; focus is on a control still inside.
        const dialog = screen.getByRole('dialog', { name: 'Edit 1 item' })
        expect(dialog.contains(document.activeElement)).toBe(true)
        // Backwards too: the trap takes Shift+Tab rather than letting it reach
        // the page. (Dispatched by hand and checked for being cancelled, which
        // is what keeps a browser's focus in place: here user-event's own Tab
        // moved focus even though the trap had cancelled the keydown.)
        const shiftTab = new KeyboardEvent('keydown', {
          key: 'Tab',
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        })
        document.activeElement!.dispatchEvent(shiftTab)
        expect(shiftTab.defaultPrevented).toBe(true)
        expect(dialog.contains(document.activeElement)).toBe(true)
        await userEvent.keyboard('{Escape}')
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      })

      it('can be closed while the selection is still being read', async () => {
        mockGet.mockResolvedValue([listed('s1', 'Alpha')])
        vi.mocked(bulk.readSystems).mockReturnValue(new Promise(() => {}) as never)
        renderView()
        await screen.findByText('Alpha')
        await userEvent.click(screen.getByRole('button', { name: /select/i }))
        await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))
        await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))
        const dialog = screen.getByRole('dialog', { name: 'Edit 1 item' })
        expect(within(dialog).getByRole('status')).toHaveTextContent('Loading…')
        await userEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      })

      it('does the same in the Armory', async () => {
        mockGet.mockResolvedValue([listed('w1', 'Warfare')])
        renderView({ gameType: 'wargame' })
        await screen.findByText('Warfare')
        await openBulkEdit(['Warfare'])
        expect(bulk.readSystems).toHaveBeenCalledWith(['w1'])
        expect((screen.getByLabelText('Description') as HTMLTextAreaElement).value).toBe(WHOLE)
      })
    })

    // Bulk tag/edit are undefined for a container (it holds systems, not books).
    it('never sweeps a parent container into a shift-click range', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Alpha' }),
        makeSystem({
          id: 'ctr',
          name: 'Dungeons & Dragons',
          container_kind: 'parent',
          book_count: 0,
          child_count: 3,
        }),
        makeSystem({ id: 's2', name: 'Beta' }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      await userEvent.click(screen.getByRole('button', { name: /select/i }))
      await userEvent.click(screen.getByRole('button', { name: 'Select Alpha' }))
      // Shift-click the far end: the range spans the container in display order.
      // Hold Shift through the click: user-event has no shiftKey click option.
      const user = userEvent.setup()
      await user.keyboard('{Shift>}')
      await user.click(screen.getByRole('button', { name: 'Select Beta' }))
      await user.keyboard('{/Shift}')
      await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))

      // Both ordinary systems, and only those two.
      expect(await screen.findByText(/edit 2 items/i)).toBeInTheDocument()
    })

    it('leaves a parent container clickable as a link in bulk mode', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 's1', name: 'Alpha' }),
        makeSystem({
          id: 'ctr',
          name: 'Dungeons & Dragons',
          container_kind: 'parent',
          book_count: 0,
          child_count: 3,
        }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Alpha')).toBeInTheDocument())

      await userEvent.click(screen.getByRole('button', { name: /select/i }))
      expect(screen.getByRole('link', { name: /Dungeons & Dragons,/ })).toHaveAttribute(
        'href',
        '/library/system/ctr'
      )
    })
  })

  // A container card and its children are never both in the grid: grouped shows
  // the container, flattened shows the children in its place (issue #301).
  describe('container group toggle', () => {
    const withContainer = () => [
      makeSystem({ id: 's1', name: 'Standalone' }),
      makeSystem({
        id: 'ctr',
        name: 'Dungeons & Dragons',
        container_kind: 'parent',
        book_count: 0,
        child_count: 2,
      }),
      makeSystem({ id: 'c1', name: 'D&D 5e', parent_id: 'ctr' }),
      makeSystem({ id: 'c2', name: 'D&D 4e', parent_id: 'ctr' }),
    ]

    const toggle = () => screen.getByRole('switch', { name: /group collections/i })

    it('shows the container and hides its children by default', async () => {
      mockGet.mockResolvedValue(withContainer())
      renderView()
      await waitFor(() => expect(screen.getByText('Standalone')).toBeInTheDocument())

      expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument()
      expect(screen.queryByText('D&D 5e')).not.toBeInTheDocument()
    })

    it('swaps the container for its children when toggled off', async () => {
      mockGet.mockResolvedValue(withContainer())
      renderView()
      await waitFor(() => expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument())

      await userEvent.click(toggle())

      expect(screen.getByText('D&D 5e')).toBeInTheDocument()
      expect(screen.getByText('D&D 4e')).toBeInTheDocument()
      expect(screen.queryByText('Dungeons & Dragons')).not.toBeInTheDocument()
      // Systems outside any container are unaffected either way.
      expect(screen.getByText('Standalone')).toBeInTheDocument()
    })

    it('persists the choice as a user preference', async () => {
      mockGet.mockResolvedValue(withContainer())
      renderView()
      await waitFor(() => expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument())

      await userEvent.click(toggle())

      expect(mockUserPrefs.systemsGrouped).toBe(false)
    })

    // Issue #446: a container's shared-library/ books are on no child's shelf,
    // so the flattened grid keeps the container's card for them.
    it('keeps a container holding shared books when flattened', async () => {
      mockGet.mockResolvedValue(
        withContainer().map((s) => (s.id === 'ctr' ? { ...s, book_count: 3 } : s))
      )
      renderView()
      await waitFor(() => expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument())

      await userEvent.click(toggle())

      expect(screen.getByText('D&D 5e')).toBeInTheDocument()
      expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument()
    })

    // Issue #1079: a container's own shelf is empty, its editions are not.
    describe('sorted by book count', () => {
      const sized = () =>
        withContainer().map((s) =>
          s.id === 'ctr'
            ? { ...s, book_count: 1, collection_book_count: 9 }
            : s.id === 's1'
              ? { ...s, book_count: 5, collection_book_count: 5 }
              : { ...s, book_count: 4, collection_book_count: 4 }
        )
      const renderSorted = () =>
        render(
          <MemoryRouter initialEntries={['/library?sort=book_count&order=desc']}>
            <LibraryView />
          </MemoryRouter>
        )
      const before = (a: HTMLElement, b: HTMLElement) =>
        Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)

      it('ranks a grouped container by the books it holds', async () => {
        mockGet.mockResolvedValue(sized())
        renderSorted()
        const container = await screen.findByText('Dungeons & Dragons')
        expect(before(container, screen.getByText('Standalone'))).toBe(true)
      })

      it('ranks a flattened container by its own shelf, its children beside it', async () => {
        mockUserPrefs = { ...mockUserPrefs, systemsGrouped: false }
        mockGet.mockResolvedValue(sized())
        renderSorted()
        const child = await screen.findByText('D&D 5e')
        const container = screen.getByText('Dungeons & Dragons')
        expect(before(child, container)).toBe(true)
        expect(before(screen.getByText('Standalone'), container)).toBe(true)
      })
    })

    it('starts flattened when the stored preference says so', async () => {
      mockUserPrefs = { ...mockUserPrefs, systemsGrouped: false }
      mockGet.mockResolvedValue(withContainer())
      renderView()
      await waitFor(() => expect(screen.getByText('D&D 5e')).toBeInTheDocument())

      expect(screen.queryByText('Dungeons & Dragons')).not.toBeInTheDocument()
    })

    it('hides the toggle when no container is present', async () => {
      mockGet.mockResolvedValue([makeSystem({ id: 's1', name: 'Standalone' })])
      renderView()
      await waitFor(() => expect(screen.getByText('Standalone')).toBeInTheDocument())

      expect(screen.queryByRole('switch', { name: /group collections/i })).not.toBeInTheDocument()
    })

    // A family holding a parent-system container (issue #301): flattening must
    // reach the leaf systems, not surface the inner shelf as if it were a game.
    it('flattens nested containers down to their leaf systems', async () => {
      mockGet.mockResolvedValue([
        makeSystem({
          id: 'fam',
          name: 'd20 System',
          container_kind: 'family',
          book_count: 0,
          child_count: 1,
        }),
        makeSystem({
          id: 'pf',
          name: 'Pathfinder',
          container_kind: 'parent',
          parent_id: 'fam',
          book_count: 0,
          child_count: 2,
        }),
        makeSystem({ id: 'pf1', name: 'Pathfinder 1e', parent_id: 'pf' }),
        makeSystem({ id: 'pf2', name: 'Pathfinder 2e', parent_id: 'pf' }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('d20 System')).toBeInTheDocument())

      await userEvent.click(toggle())

      expect(screen.getByText('Pathfinder 1e')).toBeInTheDocument()
      expect(screen.getByText('Pathfinder 2e')).toBeInTheDocument()
      // Neither shelf remains: both are containers, not games.
      expect(screen.queryByText('d20 System')).not.toBeInTheDocument()
      expect(screen.queryByText('Pathfinder')).not.toBeInTheDocument()
    })

    // The one-page collection exists precisely to keep a pile of tiny games out
    // of the main grid, so flattening must not spill them into it.
    it('never flattens a one-page collection into the grid', async () => {
      mockGet.mockResolvedValue([
        // A flattenable container, so the toggle is present at all.
        makeSystem({
          id: 'ctr',
          name: 'Dungeons & Dragons',
          container_kind: 'parent',
          book_count: 0,
          child_count: 1,
        }),
        makeSystem({ id: 'c1', name: 'D&D 5e', parent_id: 'ctr' }),
        makeSystem({
          id: 'op',
          name: 'One-Page RPGs',
          container_kind: 'one-page',
          is_one_page: true,
          book_count: 0,
          child_count: 2,
        }),
        makeSystem({ id: 'h1', name: 'Honey Heist', parent_id: 'op', parent_is_one_page: true }),
        makeSystem({
          id: 'h2',
          name: 'Lasers And Feelings',
          parent_id: 'op',
          parent_is_one_page: true,
        }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument())

      await userEvent.click(toggle())

      expect(screen.queryByText('Honey Heist')).not.toBeInTheDocument()
      expect(screen.queryByText('Lasers And Feelings')).not.toBeInTheDocument()
      // The collection keeps its chip in the Special Collections strip, and the
      // ordinary container still flattens as usual.
      // Chips prettify the stored slug-like name ("One-Page RPGs" → "One Page RPGs").
      expect(screen.getByText('One Page RPGs')).toBeInTheDocument()
      expect(screen.getByText('D&D 5e')).toBeInTheDocument()
    })

    it('flattens a generic .container shelf like any other', async () => {
      mockGet.mockResolvedValue([
        makeSystem({
          id: 'gen',
          name: 'My Shelf',
          container_kind: 'generic',
          book_count: 0,
          child_count: 2,
        }),
        makeSystem({ id: 'g1', name: 'Game D', parent_id: 'gen' }),
        makeSystem({ id: 'g2', name: 'Game E', parent_id: 'gen' }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('My Shelf')).toBeInTheDocument())

      await userEvent.click(toggle())

      expect(screen.getByText('Game D')).toBeInTheDocument()
      expect(screen.getByText('Game E')).toBeInTheDocument()
      expect(screen.queryByText('My Shelf')).not.toBeInTheDocument()
    })

    it('requests children so flattening needs no second fetch', async () => {
      mockGet.mockResolvedValue(withContainer())
      renderView()
      await waitFor(() => expect(screen.getByText('Standalone')).toBeInTheDocument())

      expect(api.get).toHaveBeenCalledWith(
        '/systems?include_children=true&game_type=ttrpg&description_chars=280&fields=card'
      )
    })
  })

  it.each([
    ['az', ['Aardvark', 'Zebra']],
    ['za', ['Zebra', 'Aardvark']],
  ])('starts in the order set in Preferences (%s)', async (librarySort, names) => {
    mockUserPrefs = { ...mockUserPrefs, librarySort }
    mockGet.mockResolvedValue([
      makeSystem({ id: 'a', name: 'Aardvark' }),
      makeSystem({ id: 'z', name: 'Zebra' }),
    ])
    renderView()
    await screen.findByText('Zebra')
    expect(screen.getAllByText(/^(Aardvark|Zebra)$/).map((el) => el.textContent)).toEqual(names)
  })

  it('names the page for screen readers and the tab', async () => {
    mockRecentBooks = []
    mockGet.mockResolvedValue([makeSystem()])
    renderView()
    expect(await screen.findByRole('heading', { level: 1, name: 'Library' })).toBeInTheDocument()
    expect(document.title).toBe('Library - Grimoire')
    // The systems grid is a list, so a screen reader can say how many.
    expect(screen.getAllByRole('list').length).toBeGreaterThan(0)
  })

  describe('recently opened', () => {
    it('makes each recent book a real link that resumes the book', async () => {
      mockGet.mockResolvedValue([makeSystem()])
      renderView()
      const link = await screen.findByRole('link', { name: /recent book/i })
      expect(link).toHaveAttribute('href', '/library/book/b1?page=1')
      expect(
        screen.getByRole('heading', { level: 2, name: /recently opened/i })
      ).toBeInTheDocument()
    })

    beforeEach(() => {
      mockRecentBooks = [{ id: 'b1', title: 'Recent Book', has_thumbnail: false, page_count: 10 }]
    })

    it('always shows the remove button for recent books', async () => {
      mockGet.mockResolvedValue([makeSystem()])
      renderView()
      await waitFor(() => expect(screen.getByText('Recent Book')).toBeInTheDocument())

      const removeBtn = screen.getByRole('button', {
        name: /remove recent book from recently opened/i,
      })
      // Always visible — not gated behind hover (no opacity:0).
      expect(removeBtn).toBeInTheDocument()
      expect(removeBtn.style.opacity).not.toBe('0')

      await userEvent.click(removeBtn)
      expect(mockRemoveRecentBook).toHaveBeenCalledWith('b1')
    })

    it('collapses and expands the recently opened section', async () => {
      mockGet.mockResolvedValue([makeSystem()])
      renderView()
      await waitFor(() => expect(screen.getByText('Recent Book')).toBeInTheDocument())

      const header = screen.getByRole('button', { name: /^recently opened$/i })
      expect(header).toHaveAttribute('aria-expanded', 'true')

      await userEvent.click(header)
      expect(header).toHaveAttribute('aria-expanded', 'false')
      expect(mockUserPrefs.recentCollapsed).toBe(true)
    })

    it('starts collapsed when the pref is set', async () => {
      mockUserPrefs = { ...mockUserPrefs, recentCollapsed: true }
      mockGet.mockResolvedValue([makeSystem()])
      renderView()
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /^recently opened$/i })).toBeInTheDocument()
      )
      expect(screen.getByRole('button', { name: /^recently opened$/i })).toHaveAttribute(
        'aria-expanded',
        'false'
      )
    })
  })

  describe('sort/filter and special collections', () => {
    beforeEach(() => {
      mockUserPrefs = { cardSize: 'comfortable' }
    })

    it('groups one-page systems with the special collection section', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 'normal', name: 'Normal System' }),
        makeSystem({ id: 'onepage', name: 'Tiny RPGs', is_one_page: true }),
        makeSystem({ id: 'agnostic', name: 'Zines', is_system_agnostic: true }),
      ])
      renderView()
      // Special section heading (agnosticTitle) renders when specials exist.
      await waitFor(() => expect(screen.getByText('Tiny RPGs')).toBeInTheDocument())
      expect(screen.getByText('Zines')).toBeInTheDocument()
    })

    it('renders the sort control and reorders by name descending', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 'a', name: 'Aardvark' }),
        makeSystem({ id: 'z', name: 'Zebra' }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Aardvark')).toBeInTheDocument())
      // Flip the order toggle; both systems still render, now Zebra first.
      const orderBtn = screen.getByLabelText(/ascending|descending/i)
      await userEvent.click(orderBtn)
      const names = screen.getAllByText(/Aardvark|Zebra/).map((n) => n.textContent)
      expect(names.indexOf('Zebra')).toBeLessThan(names.indexOf('Aardvark'))
    })

    it('offers genre and family filter options derived from systems', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 'g', name: 'GenreSys', genres: ['Fantasy'], system_family: 'Fate' }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('GenreSys')).toBeInTheDocument())
      // The derived filter options appear in the modal's selects (real i18n
      // labels: "Genre" / "System family").
      await openFilters()
      const genreSelect = screen.getByLabelText('Genre')
      expect(genreSelect.querySelector('option[value="Fantasy"]')).toBeTruthy()
      const familySelect = screen.getByLabelText('System family')
      expect(familySelect.querySelector('option[value="Fate"]')).toBeTruthy()
    })
  })
  describe('system containers (issues #261, #262)', () => {
    it('shows a parent-system container that has no books of its own', async () => {
      mockGet.mockResolvedValue([
        makeSystem({
          id: 'ctr',
          name: 'Dungeons & Dragons',
          container_kind: 'parent',
          book_count: 0,
          child_count: 3,
        }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('Dungeons & Dragons')).toBeInTheDocument())
    })

    it('still hides an ordinary system with no books', async () => {
      mockGet.mockResolvedValue([makeSystem({ id: 'empty', name: 'Empty System', book_count: 0 })])
      renderView()
      // An all-empty library falls back to the "0 game systems" empty state.
      await waitFor(() =>
        expect(screen.getByText('0 game systems in your library')).toBeInTheDocument()
      )
      expect(screen.queryByText('Empty System')).not.toBeInTheDocument()
    })

    it('hides a container that has no children yet', async () => {
      mockGet.mockResolvedValue([
        makeSystem({
          id: 'ctr-empty',
          name: 'Empty Container',
          container_kind: 'parent',
          book_count: 0,
          child_count: 0,
        }),
      ])
      renderView()
      await waitFor(() =>
        expect(screen.getByText('0 game systems in your library')).toBeInTheDocument()
      )
      expect(screen.queryByText('Empty Container')).not.toBeInTheDocument()
    })

    it('puts a one-page container in the special collections strip', async () => {
      mockGet.mockResolvedValue([
        makeSystem({
          id: 'op',
          name: 'one-page-rpgs',
          is_one_page: true,
          container_kind: 'one-page',
          book_count: 0,
          child_count: 7,
        }),
      ])
      renderView()
      await waitFor(() => expect(screen.getByText('One Page RPGs')).toBeInTheDocument())
      expect(screen.getByText('Special Collections')).toBeInTheDocument()
    })
  })
  describe('subtitle count (filtered vs total)', () => {
    it('shows the plain total when nothing is filtered out', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 'a', name: 'Alpha' }),
        makeSystem({ id: 'b', name: 'Beta' }),
      ])
      renderView()
      await waitFor(() =>
        expect(screen.getByText('2 game systems in your library')).toBeInTheDocument()
      )
    })

    it('switches to "x of y" once a filter hides something', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ id: 'sys-fav', name: 'Favorite System' }),
        makeSystem({ id: 'sys-other', name: 'Other System' }),
        makeSystem({ id: 'sys-third', name: 'Third System' }),
      ])
      mockIsFavorite.mockImplementation(
        (type: string, id: string) => type === 'system' && id === 'sys-fav'
      )

      renderView()
      await waitFor(() =>
        expect(screen.getByText('3 game systems in your library')).toBeInTheDocument()
      )

      await openFilters()
      await userEvent.click(screen.getByRole('checkbox', { name: /Favorites/ }))

      expect(screen.getByText('Displaying 1 of 3 game systems in your library')).toBeInTheDocument()
      expect(screen.queryByText('3 game systems in your library')).not.toBeInTheDocument()
    })

    it('counts only systems the grid could show, not hidden children', async () => {
      // Grouped by default, so the container's child is not a grid row — the
      // denominator must not count it, or an unfiltered view would read
      // "2 of 3".
      mockGet.mockResolvedValue([
        makeSystem({
          id: 'ctr',
          name: 'Dungeons & Dragons',
          container_kind: 'parent',
          book_count: 0,
          child_count: 1,
        }),
        makeSystem({ id: 'kid', name: 'D&D 5e', parent_id: 'ctr' }),
        makeSystem({ id: 'plain', name: 'Fate Core' }),
      ])
      renderView()
      await waitFor(() =>
        expect(screen.getByText('2 game systems in your library')).toBeInTheDocument()
      )
    })
  })

  describe('large libraries', () => {
    const many = () =>
      Array.from({ length: 36 }, (_, i) =>
        makeSystem({
          id: `s${i}`,
          name: `${'ABCDEF'[i % 6]}system ${String(i).padStart(2, '0')}`,
          year: 1980 + i,
        })
      )

    beforeEach(() => {
      Element.prototype.scrollIntoView = vi.fn()
    })

    it('searches by name from the box above the grid, and / jumps to it', async () => {
      mockGet.mockResolvedValue([
        makeSystem({ name: 'Dragonbane' }),
        makeSystem({ name: 'Mothership' }),
      ])
      renderView()
      const search = await screen.findByRole('textbox', { name: 'Find a system…' })
      fireEvent.keyDown(document.body, { key: '/' })
      expect(document.activeElement).toBe(search)
      fireEvent.change(search, { target: { value: 'drag' } })
      await waitFor(() => expect(screen.queryByText('Mothership')).not.toBeInTheDocument())
      expect(screen.getByText('Dragonbane')).toBeInTheDocument()
    })

    it('mounts only the rows in view of a large library', async () => {
      mockGet.mockResolvedValue(
        Array.from({ length: 3800 }, (_, i) =>
          makeSystem({ id: `b${i}`, name: `Game ${String(i).padStart(4, '0')}` })
        )
      )
      showRows(rowsFrom(0, 4))
      renderView()
      await screen.findByText('Game 0000')
      // jsdom measures no width, so each row is one card: four rows, four cards.
      expect(screen.getAllByRole('listitem')).toHaveLength(4)
      expect(screen.queryByText('Game 0004')).not.toBeInTheDocument()
      // Each card still says where it sits in the whole library.
      expect(screen.getAllByRole('listitem')[3]).toHaveAttribute('aria-setsize', '3800')
      expect(screen.getByText('3800 game systems in your library')).toBeInTheDocument()
    })

    it('jumps to a letter whose cards are not mounted, then lights it', async () => {
      mockGet.mockResolvedValue(many())
      // Only the A's are in view: the D's start at row 18 and are not in the DOM.
      showRows(rowsFrom(0, 4))
      renderView()
      const rail = await screen.findByRole('navigation', { name: 'Jump to systems by letter' })
      expect(screen.queryByText('Dsystem 03')).not.toBeInTheDocument()
      expect(within(rail).getByRole('link', { name: 'A, 6 systems' })).toHaveAttribute(
        'aria-current',
        'location'
      )
      fireEvent.click(within(rail).getByRole('link', { name: 'D, 6 systems' }))
      // The grid is asked to scroll to the first D, which mounts it...
      expect(scrolledTo).toEqual([18])
      // ...focus follows once it draws, and the rail lights D from the new window.
      await waitFor(() =>
        expect(document.activeElement?.closest('[data-index-key]')).toHaveAttribute(
          'data-index-key',
          'D'
        )
      )
      await waitFor(() =>
        expect(within(rail).getByRole('link', { name: 'D, 6 systems' })).toHaveAttribute(
          'aria-current',
          'location'
        )
      )
    })

    it('lights a letter whose first card shares a row with the one before', async () => {
      // Four cards a row: row 1 holds the last two A's and the first two B's.
      const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1000)
      // Even if this fails: a width left behind changes the next test's rows.
      onTestFinished(() => width.mockRestore())
      mockGet.mockResolvedValue(many())
      showRows(rowsFrom(1, 3))
      renderView()
      const rail = await screen.findByRole('navigation', { name: 'Jump to systems by letter' })
      // Row 1 is at the top, so the B's have been reached, not just the A's. The
      // grid says which row that is after it draws, so the rail can be there first.
      await waitFor(() =>
        expect(within(rail).getByRole('link', { name: 'B, 6 systems' })).toHaveAttribute(
          'aria-current',
          'location'
        )
      )
    })

    it('selects a shift-click range across cards that are not mounted', async () => {
      const systems = many()
      // A container in the middle of the range: it must not be swept in.
      systems.splice(
        20,
        0,
        makeSystem({
          id: 'ctr',
          name: 'Dcontainer',
          container_kind: 'parent',
          book_count: 0,
          child_count: 2,
        })
      )
      mockGet.mockResolvedValue(systems)
      showRows(rowsFrom(0, 2))
      renderView()
      await screen.findByText('Asystem 00')
      await userEvent.click(screen.getByRole('button', { name: /select/i }))
      await userEvent.click(screen.getByRole('button', { name: 'Select Asystem 00' }))
      // Scroll to the far end: the first card unmounts, the last one mounts.
      act(() => showRows(rowsFrom(33, 4)))
      expect(screen.queryByText('Asystem 00')).not.toBeInTheDocument()
      const user = userEvent.setup()
      await user.keyboard('{Shift>}')
      await user.click(screen.getByRole('button', { name: 'Select Fsystem 35' }))
      await user.keyboard('{/Shift}')
      await userEvent.click(screen.getByRole('button', { name: /bulk edit/i }))
      // Every system from the first to the last, none of them mounted together,
      // and the container left out.
      expect(await screen.findByText(/edit 36 items/i)).toBeInTheDocument()
    })

    it('letters a large library and indexes it', async () => {
      mockGet.mockResolvedValue(many())
      renderView()
      const rail = await screen.findByRole('navigation', { name: 'Jump to systems by letter' })
      expect(
        within(rail)
          .getAllByRole('link')
          .map((l) => l.textContent)
      ).toEqual(['A', 'B', 'C', 'D', 'E', 'F'])
      // One continuous grid: no letter headings break it up.
      expect(screen.queryByRole('heading', { name: 'D6 systems' })).not.toBeInTheDocument()
      fireEvent.click(within(rail).getByRole('link', { name: 'D, 6 systems' }))
      // Focus lands on the first D system's card, once the grid has drawn it.
      await waitFor(() =>
        expect(document.activeElement?.closest('[data-index-key]')).toHaveAttribute(
          'data-index-key',
          'D'
        )
      )
    })

    it('indexes by decade when sorted by year', async () => {
      mockGet.mockResolvedValue(many())
      render(
        <MemoryRouter initialEntries={['/library?sort=year']}>
          <LibraryView />
        </MemoryRouter>
      )
      const rail = await screen.findByRole('navigation', { name: 'Jump to systems by letter' })
      expect(
        within(rail)
          .getAllByRole('link')
          .map((l) => l.textContent)
      ).toEqual(['1980s', '1990s', '2000s', '2010s'])
    })

    it('has no index when sorted by book count', async () => {
      mockGet.mockResolvedValue(many())
      render(
        <MemoryRouter initialEntries={['/library?sort=book_count']}>
          <LibraryView />
        </MemoryRouter>
      )
      await screen.findByText('Asystem 00')
      expect(
        screen.queryByRole('navigation', { name: 'Jump to systems by letter' })
      ).not.toBeInTheDocument()
    })

    it('shows pinned systems at the top', async () => {
      const systems = many()
      mockGet.mockImplementation((url: string) =>
        Promise.resolve(
          url.startsWith('/pins')
            ? {
                pins: [
                  { id: 'p1', collection: 'systems', target: 's3' },
                  { id: 'p2', collection: 'systems', target: 'gone' },
                ],
              }
            : systems
        )
      )
      renderView()
      const strip = await screen.findByRole('navigation', { name: 'Pinned systems' })
      expect(within(strip).getAllByRole('link')).toHaveLength(1)
      expect(within(strip).getByRole('link', { name: 'Dsystem 03' })).toHaveAttribute(
        'href',
        '/library/system/s3'
      )
    })
  })

  describe('the Armory', () => {
    it('lists the wargame systems, linked under /armory', async () => {
      mockGet.mockResolvedValue([makeSystem({ id: 'w1', name: 'Warhammer 40,000' })])
      renderView({ gameType: 'wargame' })
      const link = await screen.findByRole('link', { name: /Warhammer 40,000/ })
      expect(link).toHaveAttribute('href', '/armory/system/w1')
      expect(api.get).toHaveBeenCalledWith(
        '/systems?include_children=true&game_type=wargame&description_chars=280&fields=card'
      )
      expect(screen.getByRole('heading', { level: 1, name: 'Armory' })).toBeInTheDocument()
      expect(screen.getByRole('heading', { level: 2, name: 'Your Armory' })).toBeInTheDocument()
      expect(screen.getByPlaceholderText('Find a wargame…')).toBeInTheDocument()
    })

    it("uses the Armory's saved filters, not the Library's", async () => {
      mockGet.mockResolvedValue([makeSystem()])
      renderView({ gameType: 'wargame' })
      await screen.findByText('Test System')
      expect(api.get).toHaveBeenCalledWith('/saved-filters?scope=armory-systems')
      expect(api.get).not.toHaveBeenCalledWith('/saved-filters?scope=systems')
    })

    it('leaves recently opened books to the library', async () => {
      mockRecentBooks = [{ id: 'b1', title: 'Recent Book', has_thumbnail: false, page_count: 10 }]
      mockGet.mockResolvedValue([makeSystem()])
      renderView({ gameType: 'wargame' })
      await screen.findByText('Test System')
      expect(screen.queryByRole('heading', { name: /recently opened/i })).toBeNull()
    })

    it('says where wargame books go when it is empty', async () => {
      mockGet.mockResolvedValue([])
      renderView({ gameType: 'wargame' })
      expect(await screen.findByText(/armory\/<Game>\/Factions/)).toBeInTheDocument()
    })
  })
})
