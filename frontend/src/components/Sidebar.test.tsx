import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import type { ComponentProps } from 'react'
import Sidebar from './Sidebar'
import type { Schema } from '../api'

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

// Stub AboutModal so Sidebar tests don't need to worry about portal/modal internals
vi.mock('./AboutModal', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div data-testid="about-modal">
      <button onClick={onClose}>Close About</button>
    </div>
  ),
}))

// The update check goes through our backend proxy (api.get('/latest-release')).
vi.mock('../api', () => ({
  default: { get: vi.fn() },
}))

// Hovering a destination fetches its view ahead of the click (issue #708).
vi.mock('./routeViews', () => ({ preloadRoute: vi.fn() }))

import api from '../api'
import { preloadRoute } from './routeViews'

const DISMISSED_KEY = 'grimoire_update_dismissed'

const baseStats: Schema<'StatsResponse'> = {
  game_systems: 5,
  books: 42,
  indexed_books: 40,
  total_pages: 10000,
  maps: 8,
  tokens: 30,
  audio: 3,
  models: 2,
  total_size_mb: 512,
  library_size_mb: 2048,
}

const baseAbout = {
  version: '1.2.0',
  commit_hash: 'abc123def456',
  python_version: '3.12.0',
}

const baseUser = { username: 'jdoe', display_name: 'Jane Doe', role: 'player' }

// Drive the update check: resolve api.get('/latest-release') with the given
// version (tag_name-style "v2.0.0" accepted for parity with the old fixtures),
// or reject to simulate an unreachable backend.
function mockLatest(tagName: string | null = null, { reject = false } = {}) {
  if (reject) {
    vi.mocked(api.get).mockRejectedValue(new Error('network error'))
    return
  }
  vi.mocked(api.get).mockResolvedValue({
    latest_version: tagName ? tagName.replace(/^v/, '') : null,
  })
}

// Let the release check resolve and render before asserting on its outcome.
// Waiting only for api.get to be *called* asserts before the answer lands, so a
// "no banner" check would pass whatever the answer was.
async function settle() {
  await waitFor(() => expect(api.get).toHaveBeenCalledWith('/latest-release'))
  await act(async () => {})
}

function renderSidebar(props: Partial<ComponentProps<typeof Sidebar>> = {}) {
  return render(
    <MemoryRouter>
      <Sidebar
        user={baseUser}
        onLogout={vi.fn()}
        stats={baseStats}
        about={baseAbout}
        uiSettings={{}}
        {...props}
      />
    </MemoryRouter>
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  // Default: no newer release, so no update banner appears
  mockLatest(null)
})

afterEach(() => {
  vi.restoreAllMocks()
})

// ---------------------------------------------------------------------------
// User display (existing)
// ---------------------------------------------------------------------------

describe('Sidebar user display', () => {
  it('shows display_name when set', () => {
    renderSidebar()
    expect(screen.getByText('Jane Doe')).toBeTruthy()
    expect(screen.queryByText('jdoe')).toBeNull()
  })

  it('falls back to username when display_name is not set', () => {
    renderSidebar({ user: { username: 'jdoe', display_name: null, role: 'player' } })
    expect(screen.getByText('jdoe')).toBeTruthy()
  })

  it('falls back to username when display_name is empty string', () => {
    renderSidebar({ user: { username: 'jdoe', display_name: '', role: 'player' } })
    expect(screen.getByText('jdoe')).toBeTruthy()
  })

  it('shows user role', () => {
    renderSidebar({ user: { username: 'jdoe', display_name: null, role: 'admin' } })
    expect(screen.getByText('admin')).toBeTruthy()
  })

  it('renders nothing in the user section when user is null', () => {
    renderSidebar({ user: null })
    expect(screen.queryByLabelText('Log out')).toBeNull()
  })
})

describe('Sidebar on a short window', () => {
  // jsdom lays nothing out, so this pins the style that keeps a tall sidebar
  // scrolling inside itself rather than scrolling the page (issue #963).
  it('scrolls its own content instead of growing past the shell', () => {
    renderSidebar()
    const scroller = screen.getByTestId('sidebar-scroll')
    expect(scroller).toContainElement(screen.getByRole('navigation'))
    expect(scroller.style.overflowY).toBe('auto')
    expect(scroller.style.overflowX).toBe('hidden')
    // It takes the room left below the logo, and no more.
    expect(scroller.style.minHeight).toBe('0px')
    const sidebar = scroller.parentElement!
    expect(sidebar.style.height).toBe('100%')
    expect(sidebar.style.overflow).toBe('hidden')
  })

  // A scrollbar beside the logo took the app name's last few pixels, and the
  // app-wide word breaking split it as "GRIMOIR / E" (issue #1111).
  it('keeps the app name out of the scrolling part, on one line', () => {
    renderSidebar()
    const name = screen.getByText('GRIMOIRE')
    const scroller = screen.getByTestId('sidebar-scroll')
    expect(scroller).not.toContainElement(name)
    // The whole header sits above it, logo included.
    const logo = document.querySelector('img[src="/grimoire-logo.svg"]') as HTMLElement
    expect(logo).not.toBeNull()
    expect(scroller).not.toContainElement(logo)
    expect(name.style.whiteSpace).toBe('nowrap')
  })
})

// ---------------------------------------------------------------------------
// Navigation visibility (existing)
// ---------------------------------------------------------------------------

describe('Sidebar navigation visibility', () => {
  it('shows campaigns link by default', () => {
    renderSidebar()
    expect(screen.getByText('Campaigns')).toBeTruthy()
  })

  it('hides campaigns link when hide_campaigns is true', () => {
    renderSidebar({ uiSettings: { hide_campaigns: true } })
    expect(screen.queryByText('Campaigns')).toBeNull()
  })

  it('lists the Armory between Library and Maps once it holds a book', () => {
    renderSidebar({ stats: { ...baseStats, armory_books: 4 } })
    const links = screen.getAllByRole('link').map((l) => l.getAttribute('href'))
    expect(links.indexOf('/armory')).toBe(links.indexOf('/library') + 1)
    expect(links.indexOf('/maps')).toBe(links.indexOf('/armory') + 1)
  })

  it('leaves an empty Armory to admins, and a hidden one to no one', () => {
    const { unmount } = renderSidebar({ stats: { ...baseStats, armory_books: 0 } })
    expect(screen.queryByRole('link', { name: 'Armory' })).toBeNull()
    unmount()
    const admin = renderSidebar({ user: { ...baseUser, role: 'admin' } })
    expect(screen.getByRole('link', { name: 'Armory' })).toHaveAttribute('href', '/armory')
    admin.unmount()
    renderSidebar({
      user: { ...baseUser, role: 'admin' },
      uiSettings: { hide_armory: true },
    })
    expect(screen.queryByRole('link', { name: 'Armory' })).toBeNull()
  })

  it('lists Leagues then Armies after Campaigns and Characters', () => {
    // Leagues come before the armies played in them, as campaigns do characters.
    renderSidebar()
    const names = screen.getAllByRole('link').map((l) => l.textContent)
    const at = (name: string) => names.indexOf(name)
    expect(at('Characters')).toBe(at('Campaigns') + 1)
    expect(at('Leagues')).toBe(at('Characters') + 1)
    expect(at('Armies')).toBe(at('Leagues') + 1)
    expect(screen.getByRole('link', { name: 'Armies' })).toHaveAttribute('href', '/armies')
    expect(screen.getByRole('link', { name: 'Leagues' })).toHaveAttribute('href', '/leagues')
  })

  it('hides Armies and Leagues each on its own setting, and from guests', () => {
    const { unmount } = renderSidebar({ uiSettings: { hide_armies: true } })
    expect(screen.queryByText('Armies')).toBeNull()
    expect(screen.getByText('Leagues')).toBeTruthy()
    unmount()
    const second = renderSidebar({ uiSettings: { hide_leagues: true, hide_campaigns: true } })
    expect(screen.getByText('Armies')).toBeTruthy()
    expect(screen.queryByText('Leagues')).toBeNull()
    second.unmount()
    renderSidebar({ user: { ...baseUser, role: 'guest' } })
    expect(screen.queryByText('Armies')).toBeNull()
    expect(screen.queryByText('Leagues')).toBeNull()
  })

  it('shows a league’s guest the wargaming group alone', () => {
    renderSidebar({ user: { ...baseUser, role: 'guest', guest_scope: 'wargame' } })
    expect(screen.getByRole('link', { name: 'Leagues' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Armies' })).toBeTruthy()
    expect(screen.queryByText('Campaigns')).toBeNull()
    expect(screen.queryByText('Characters')).toBeNull()
    expect(screen.queryByText('Library')).toBeNull()
  })

  it('shows a campaign’s guest the role-playing group alone', () => {
    renderSidebar({ user: { ...baseUser, role: 'guest', guest_scope: 'ttrpg' } })
    expect(screen.getByRole('link', { name: 'Campaigns' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Characters' })).toBeTruthy()
    expect(screen.queryByText('Leagues')).toBeNull()
  })

  it('heads the role-playing and wargaming links as two named groups', () => {
    renderSidebar()
    const roleplaying = screen.getByRole('group', { name: 'Role-playing' })
    // The wargaming pages are new, and say so to everyone, read aloud too.
    const wargaming = screen.getByRole('group', { name: 'Wargaming (Beta)' })
    expect(within(roleplaying).getByRole('link', { name: 'Campaigns' })).toBeInTheDocument()
    expect(within(roleplaying).getByRole('link', { name: 'Characters' })).toBeInTheDocument()
    expect(within(wargaming).getByRole('link', { name: 'Armies' })).toBeInTheDocument()
    expect(within(wargaming).getByRole('link', { name: 'Leagues' })).toBeInTheDocument()
    // The visible headers, which the group names stand in for when read aloud.
    expect(screen.getByText('Role-playing')).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByText('(Beta)').parentElement).toHaveTextContent('Wargaming(Beta)')
  })

  it('drops a group, header and all, when everything in it is hidden', () => {
    const { unmount } = renderSidebar({ uiSettings: { hide_armies: true, hide_leagues: true } })
    expect(screen.queryByRole('group', { name: /Wargaming/ })).toBeNull()
    expect(screen.queryByText('(Beta)')).toBeNull()
    unmount()
    renderSidebar({ uiSettings: { hide_campaigns: true } })
    expect(screen.queryByRole('group', { name: 'Role-playing' })).toBeNull()
    expect(screen.getByRole('group', { name: 'Wargaming (Beta)' })).toBeInTheDocument()
  })

  it('keeps the groups but not their headers when collapsed', () => {
    renderSidebar({ collapsed: true })
    expect(screen.getByRole('group', { name: 'Wargaming (Beta)' })).toBeInTheDocument()
    expect(screen.queryByText('(Beta)')).toBeNull()
  })

  it('gives a guest the role-playing group alone', () => {
    renderSidebar({ user: { ...baseUser, role: 'guest' } })
    expect(screen.getByRole('group', { name: 'Role-playing' })).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Wargaming' })).toBeNull()
  })

  it('hides the Library on its own setting', () => {
    renderSidebar({ uiSettings: { hide_library: true }, stats: { ...baseStats, armory_books: 1 } })
    expect(screen.queryByRole('link', { name: 'Library' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Armory' })).toBeInTheDocument()
  })

  it('hides maps link when hide_maps is true', () => {
    renderSidebar({ uiSettings: { hide_maps: true } })
    expect(screen.queryByText('Maps')).toBeNull()
  })

  it('shows the Tags link pointing at /tags (issue #235)', () => {
    renderSidebar()
    const tagsLink = screen.getByRole('link', { name: 'Tags' })
    expect(tagsLink).toHaveAttribute('href', '/tags')
  })

  it('does not show the Tags link for guests', () => {
    renderSidebar({ user: { ...baseUser, role: 'guest' } })
    expect(screen.queryByRole('link', { name: 'Tags' })).toBeNull()
    // Guests still see campaigns.
    expect(screen.getByText('Campaigns')).toBeTruthy()
  })
})

// ---------------------------------------------------------------------------
// Version row
// ---------------------------------------------------------------------------

describe('Sidebar version row', () => {
  it('renders the version button when stats are provided', () => {
    renderSidebar()
    expect(screen.getByRole('button', { name: /^version v/i })).toBeInTheDocument()
  })

  it('displays the current version string', () => {
    renderSidebar()
    expect(screen.getByText('v1.2.0')).toBeInTheDocument()
  })

  it('does not render the version button when about is null', () => {
    renderSidebar({ about: null })
    expect(screen.queryByRole('button', { name: /^version v/i })).toBeNull()
  })

  it('opens the About modal when the version button is clicked', () => {
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: /^version v/i }))
    expect(screen.getByTestId('about-modal')).toBeInTheDocument()
  })

  it('closes the About modal when onClose is called', () => {
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: /^version v/i }))
    fireEvent.click(screen.getByRole('button', { name: /close about/i }))
    expect(screen.queryByTestId('about-modal')).toBeNull()
  })
})

// ---------------------------------------------------------------------------
// Stats footer
// ---------------------------------------------------------------------------

describe('Sidebar stats footer', () => {
  it('shows systems stat when show_stat_systems is true', () => {
    renderSidebar({ uiSettings: { show_stat_systems: true } })
    expect(screen.getByText('Systems')).toBeInTheDocument()
  })

  it('hides systems stat when show_stat_systems is false', () => {
    renderSidebar({
      uiSettings: { show_stat_systems: false, show_stat_pages: false, show_stat_size: false },
    })
    expect(screen.queryByText('Systems')).toBeNull()
  })

  it('shows pages stat by default', () => {
    renderSidebar()
    expect(screen.getByText('Pages')).toBeInTheDocument()
  })

  it('labels the books-only size stat and shows its value', () => {
    renderSidebar({ uiSettings: { show_stat_size: true } })
    expect(screen.getByText('Books Size')).toBeInTheDocument()
    expect(screen.getByText('512 MB')).toBeInTheDocument()
  })

  it('hides the library size stat by default', () => {
    renderSidebar()
    expect(screen.queryByText('Library Size')).toBeNull()
  })

  it('shows the library size stat, in GB, when enabled', () => {
    renderSidebar({ uiSettings: { show_stat_library_size: true } })
    expect(screen.getByText('Library Size')).toBeInTheDocument()
    expect(screen.getByText('2.00 GB')).toBeInTheDocument()
  })

  it('renders the stats footer when library size is the only stat enabled', () => {
    renderSidebar({
      uiSettings: {
        show_stat_systems: false,
        show_stat_pages: false,
        show_stat_size: false,
        show_stat_library_size: true,
      },
    })
    expect(screen.getByText('Library Size')).toBeInTheDocument()
  })

  it("shows the admin's default layout, in its order, over the older flags", () => {
    renderSidebar({
      uiSettings: { sidebar_stats: ['maps', 'game_systems'], show_stat_pages: true },
    })
    expect(screen.getAllByRole('term').map((term) => term.textContent)).toEqual(['Maps', 'Systems'])
  })

  it("shows the user's own layout over the default", () => {
    renderSidebar({
      user: { ...baseUser, sidebar_stats: ['tokens'] },
      uiSettings: { sidebar_stats: ['maps', 'game_systems'] },
    })
    expect(screen.getAllByRole('term').map((term) => term.textContent)).toEqual(['Tokens'])
    expect(screen.getByRole('button', { name: 'All stats' })).toBeInTheDocument()
  })

  it('hides the stats footer while the sidebar is collapsed', () => {
    renderSidebar({ collapsed: true })
    expect(screen.queryByRole('button', { name: 'All stats' })).toBeNull()
  })

  it('version does not appear in the stats footer section', () => {
    // Version is now always in its own row below, not a toggled stat
    renderSidebar({
      uiSettings: { show_stat_systems: false, show_stat_pages: false, show_stat_size: false },
    })
    // Version button should still exist (it's always rendered when stats is set)
    expect(screen.getByRole('button', { name: /^version v/i })).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// Update banner — fetch success
// ---------------------------------------------------------------------------

describe('Sidebar update banner', () => {
  it('shows update banner when a newer version is available', async () => {
    mockLatest('v2.0.0')
    renderSidebar()
    await waitFor(() => {
      expect(screen.getByText(/update available/i)).toBeInTheDocument()
    })
    expect(screen.getByText('v2.0.0')).toBeInTheDocument()
  })

  it('does not show update banner when already on the latest version', async () => {
    mockLatest('v1.2.0') // same as baseStats.version
    renderSidebar()
    await settle()
    expect(screen.queryByText(/update available/i)).toBeNull()
  })

  it('does not show update banner when current version is newer than remote', async () => {
    mockLatest('v1.1.0')
    renderSidebar()
    await settle()
    expect(screen.queryByText(/update available/i)).toBeNull()
  })

  it('does not show update banner when fetch fails', async () => {
    mockLatest(null, { reject: true })
    renderSidebar()
    // Give time for fetch to settle
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50))
    })
    expect(screen.queryByText(/update available/i)).toBeNull()
  })

  it('does not show update banner when running a dev build', async () => {
    mockLatest('v2.0.0')
    renderSidebar({ about: { ...baseAbout, version: 'dev' } })
    await settle()
    expect(screen.queryByText(/update available/i)).toBeNull()
  })
})

// ---------------------------------------------------------------------------
// Update banner — dismiss
// ---------------------------------------------------------------------------

describe('Sidebar update banner dismiss', () => {
  it('hides the banner when X is clicked', async () => {
    mockLatest('v2.0.0')
    renderSidebar()
    await waitFor(() => {
      expect(screen.getByText(/update available/i)).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('button', { name: /dismiss update notice/i }))
    expect(screen.queryByText(/update available/i)).toBeNull()
  })

  it('saves the dismissed version to localStorage when X is clicked', async () => {
    mockLatest('v2.0.0')
    renderSidebar()
    await waitFor(() => {
      expect(screen.getByText(/update available/i)).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('button', { name: /dismiss update notice/i }))
    expect(localStorage.getItem(DISMISSED_KEY)).toBe('2.0.0')
  })

  it('does not show banner on mount when that version was already dismissed', async () => {
    localStorage.setItem(DISMISSED_KEY, '2.0.0')
    mockLatest('v2.0.0')
    renderSidebar()
    await settle()
    expect(screen.queryByText(/update available/i)).toBeNull()
  })

  it('shows banner again when a newer version than the dismissed one is available', async () => {
    localStorage.setItem(DISMISSED_KEY, '2.0.0')
    mockLatest('v2.1.0')
    renderSidebar()
    await waitFor(() => {
      expect(screen.getByText(/update available/i)).toBeInTheDocument()
    })
  })
})

describe('Sidebar — view prefetch', () => {
  beforeEach(() => {
    mockLatest()
    vi.mocked(preloadRoute).mockClear()
  })

  it('prefetches a destination when it is hovered or focused', async () => {
    renderSidebar({ user: { ...baseUser, role: 'admin' } })
    await settle()
    fireEvent.mouseEnter(screen.getByRole('link', { name: /maps/i }))
    expect(preloadRoute).toHaveBeenCalledWith('/maps')
    fireEvent.focus(screen.getByRole('link', { name: /settings/i }))
    expect(preloadRoute).toHaveBeenCalledWith('/settings')
  })

  it('prefetches the settings page from its footer button', async () => {
    renderSidebar({ user: { ...baseUser, role: 'admin' } })
    await settle()
    const settings = screen
      .getAllByRole('link')
      .find((l) => l.getAttribute('href') === '/settings')!
    fireEvent.mouseEnter(settings)
    expect(preloadRoute).toHaveBeenCalledWith('/settings')
  })
})
