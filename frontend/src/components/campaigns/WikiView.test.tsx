import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import {
  act,
  render,
  screen,
  fireEvent,
  waitFor,
  within,
  createEvent,
} from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import WikiView from './WikiView'

// jsdom's synthetic drag events drop clientY, so build the event explicitly and
// pin clientY on it — that's what the row's drop-zone math reads.
function fireDragAt(type: 'dragOver' | 'drop' | 'dragEnter', el: Element, clientY: number) {
  const ev = createEvent[type](el)
  Object.defineProperty(ev, 'clientY', { value: clientY })
  fireEvent(el, ev)
}

// EmbedCard fetches a book's title through the typed client, so the mock
// carries one — that fetch is what the embed-flicker regression test watches.
const apiGet = vi.fn(() => Promise.resolve({ title: "Player's Handbook" }))
vi.mock('../../api', () => ({
  client: { get: (...args: unknown[]) => apiGet(...(args as [])) },
  mediaUrl: (path: string) => `http://localhost${path}`,
  campaigns: {
    listWikiPages: vi.fn(),
    getWikiPage: vi.fn(),
    updateWikiPage: vi.fn(),
    reorderWikiPages: vi.fn(),
    createWikiPage: vi.fn(),
    deleteWikiPage: vi.fn(),
    hideWikiPage: vi.fn(),
    unhideWikiPage: vi.fn(),
    wikiHistory: vi.fn(),
    wikiRevision: vi.fn(),
    restoreWikiRevision: vi.fn(),
    wikiTrash: vi.fn(),
    restoreWikiTrash: vi.fn(),
    purgeWikiTrash: vi.fn(),
    exportWiki: vi.fn(),
    wikiTemplates: vi.fn(),
    useWikiTemplate: vi.fn(),
    getWikiTemplate: vi.fn(),
    listResources: vi.fn(() => Promise.resolve([])),
    searchResources: vi.fn(() => Promise.resolve([])),
    fileUrl: (cid: string, id: string) => `http://localhost/campaigns/${cid}/files/${id}`,
  },
}))

const playQueue = vi.fn()
// Records whether the view asks for the screen to be kept on (issue #1092).
const keepAwake = vi.hoisted(() => vi.fn())
vi.mock('../../hooks/useKeepAwake', () => ({ default: keepAwake }))
vi.mock('../../context/AudioPlayerContext', () => ({
  useAudioPlayer: () => ({
    playQueue,
    playNext: vi.fn(),
    togglePlay: vi.fn(),
    isCurrent: () => false,
    isPlayingId: () => false,
    inQueue: () => false,
  }),
}))

import { campaigns, type Schema } from '../../api'
import { setAccessToken } from '../../api/accessToken'
import { draftKey, writeDraft } from '../../utils/noteDrafts'
import { pageFields } from './pageFields'

// The api module is mocked above; reach its helpers as plain vi.fn()s.
const campaignsMock = campaigns as unknown as Record<keyof typeof campaigns, Mock>

// A GM campaign: visibility levels only exist where there is an audience to
// distinguish, so a personal campaign hides them entirely.
const campaign = {
  id: 'c1',
  name: 'Test',
  is_gm_campaign: true,
  viewer_is_gm: true,
  gms: [{ user_id: 'u1', display_name: 'gm' }],
  members: [],
} as unknown as Schema<'CampaignOut'>

const page = {
  id: 'p1',
  title: 'Dragons',
  slug: 'dragons',
  visibility: 'gm',
  parent_id: null,
  icon: null,
  can_edit: true,
  // The viewer authored this page, so they may also reclassify and delete it —
  // those are author-only, unlike editing (issues #232 / #233).
  is_mine: true,
  can_classify: true,
  can_delete: true,
  is_hidden: false,
  body: 'Here be dragons',
  backlinks: [],
}

function renderView(props = {}) {
  return render(
    <MemoryRouter>
      <WikiView campaign={campaign} isOwner {...props} />
    </MemoryRouter>
  )
}

describe('WikiView quick icon picker', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
    campaignsMock.updateWikiPage.mockResolvedValue(page)
  })

  it('opens the icon picker from a sidebar row without re-selecting the page', async () => {
    renderView()
    // Wait for the first page to auto-load, then forget that initial fetch.
    await screen.findByText('Here be dragons')
    campaignsMock.getWikiPage.mockClear()

    // The sidebar icon trigger carries the wiki icon aria-label.
    const triggers = await screen.findAllByRole('button', { name: 'Icon' })
    fireEvent.click(triggers[0])

    // The picker popover exposes a "No icon" option and the curated grid.
    expect(await screen.findByRole('button', { name: 'No icon' })).toBeTruthy()
    // Clicking the icon must not have triggered a page-select (which fetches it).
    expect(campaigns.getWikiPage).not.toHaveBeenCalled()
  })

  it('saves the chosen icon via updateWikiPage', async () => {
    renderView()
    const triggers = await screen.findAllByRole('button', { name: 'Icon' })
    fireEvent.click(triggers[0])

    const sword = await screen.findByRole('button', { name: 'swords' })
    fireEvent.click(sword)

    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', { icon: 'swords' })
    )
  })

  it('shows a static icon (no picker) for rows the user cannot edit', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([{ ...page, can_edit: false }])
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, can_edit: false })
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await screen.findByText('Dragons')
    expect(screen.queryByRole('button', { name: 'Icon' })).toBeNull()
  })
})

describe('WikiView visibility editor', () => {
  const campaignWithMembers = {
    id: 'c1',
    name: 'Test',
    is_gm_campaign: true,
    viewer_is_gm: true,
    gms: [{ user_id: 'u1', display_name: 'gm' }],
    members: [
      { user_id: 'u1', is_owner: true, username: 'gm' },
      { user_id: 'u2', is_owner: false, username: 'alice' },
      { user_id: 'u3', is_owner: false, username: 'bob' },
    ],
  } as unknown as Schema<'CampaignOut'>

  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, shared_user_ids: [] })
    campaignsMock.updateWikiPage.mockResolvedValue(page)
  })

  it('opens a dropdown to change the visibility level', async () => {
    renderView()
    const badge = await screen.findByRole('button', { name: 'Change visibility' })
    fireEvent.click(badge)

    // Owner sees all three levels with the renamed labels.
    const publicOpt = await screen.findByRole('radio', { name: /Public/ })
    fireEvent.click(publicOpt)

    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', {
        visibility: 'group',
        shared_user_ids: [],
        shared_write_user_ids: [],
      })
    )
  })

  it('toggles member access when the page is Private', async () => {
    campaignsMock.getWikiPage.mockResolvedValue({
      ...page,
      visibility: 'members',
      shared_user_ids: [],
    })
    render(
      <MemoryRouter>
        <WikiView campaign={campaignWithMembers} isOwner />
      </MemoryRouter>
    )
    const badge = await screen.findByRole('button', { name: 'Change visibility' })
    fireEvent.click(badge)

    // A row per member with its own Read and Write boxes.
    const alice = await screen.findByRole('checkbox', { name: 'Read access for alice' })
    fireEvent.click(alice)

    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', {
        shared_user_ids: ['u2'],
        shared_write_user_ids: [],
      })
    )
  })

  // The level is a plain badge on someone else's page. This holds even when the
  // page is editable — a public page everyone contributes to is still only
  // reclassifiable by its author (issues #232 / #233).
  it('shows a read-only badge for pages the user did not author', async () => {
    const theirs = {
      ...page,
      is_mine: false,
      can_classify: false,
      can_delete: false,
      visibility: 'group',
    }
    campaignsMock.listWikiPages.mockResolvedValue([theirs])
    campaignsMock.getWikiPage.mockResolvedValue(theirs)
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await screen.findByText('Here be dragons')
    expect(screen.queryByRole('button', { name: 'Change visibility' })).toBeNull()
  })

  // A personal campaign has exactly one viewer, so every level would mean the
  // same thing. The controls and indicators go away rather than showing a
  // choice that isn't one.
  describe('personal campaigns', () => {
    const personal = {
      id: 'c1',
      name: 'Solo',
      is_gm_campaign: false,
      viewer_is_gm: true,
      gms: [{ user_id: 'u1', display_name: 'gm' }],
      members: [],
    } as unknown as Schema<'CampaignOut'>
    const renderPersonal = () =>
      render(
        <MemoryRouter>
          <WikiView campaign={personal} isOwner />
        </MemoryRouter>
      )

    it('hides the visibility control on the open page', async () => {
      renderPersonal()
      await screen.findByText('Here be dragons')
      expect(screen.queryByRole('button', { name: 'Change visibility' })).toBeNull()
    })

    it('hides the per-row visibility glyph', async () => {
      renderPersonal()
      const title = await screen.findByText('Dragons')
      const row = title.closest('div')!
      fireEvent.mouseEnter(row)
      expect(within(row).queryByRole('button', { name: /change visibility/i })).toBeNull()
      expect(within(row).queryByRole('img', { name: /visibility/i })).toBeNull()
    })

    // Every page is author-only here, so dimming "restricted" ones would grey
    // out the whole tree while saying nothing.
    it('does not dim the page rows', async () => {
      renderPersonal()
      const title = await screen.findByText('Dragons')
      expect(title.style.opacity).toBe('1')
    })

    // Hiding exists so one person can put someone else's notes out of their own
    // way. Alone in a campaign, the only notes to hide are your own — and
    // deleting already covers that.
    it('hides the per-row and header hide buttons', async () => {
      renderPersonal()
      const title = await screen.findByText('Dragons')
      fireEvent.mouseEnter(title.closest('div')!)
      expect(screen.queryByRole('button', { name: /^Hide/ })).toBeNull()
      expect(screen.queryByRole('button', { name: /^Unhide/ })).toBeNull()
    })

    // Both filters are about telling your notes from other people's.
    it('hides the My notes and Hidden filters', async () => {
      renderPersonal()
      await screen.findByText('Dragons')
      expect(screen.queryByRole('button', { name: /My notes/i })).toBeNull()
      expect(screen.queryByRole('button', { name: /Hidden/i })).toBeNull()
    })

    // The rest of the row chrome is unaffected — only the sharing-related
    // controls go away.
    it('keeps the icon picker and the delete action', async () => {
      renderPersonal()
      const title = await screen.findByText('Dragons')
      fireEvent.mouseEnter(title.closest('div')!)
      expect(screen.getAllByRole('button', { name: 'Icon' }).length).toBeGreaterThan(0)
      // Delete lives in the *open page's* header, not the hovered tree row, so it
      // depends on a second async hop: listWikiPages resolving is what auto-opens
      // the first page, and only then does getWikiPage populate it. The tree row
      // above ("Dragons") appears after the first of those, so asserting
      // synchronously here races the second and fails outright roughly 1 run in
      // 10. find* retries until it lands.
      expect(await screen.findByRole('button', { name: /^Delete/ })).toBeTruthy()
    })
  })

  it("tints the page-title icon with the page's own colour, not its visibility", async () => {
    // Visibility is carried by its own glyph now; the icon colour is a user
    // choice, so it must be identical across visibility levels.
    for (const visibility of ['gm', 'group', 'members']) {
      campaignsMock.getWikiPage.mockResolvedValue({
        ...page,
        visibility,
        icon_color: 'blue',
        shared_user_ids: [],
      })
      const { unmount } = renderView()
      await screen.findByRole('button', { name: 'Change visibility' })
      const iconBtn = screen.getAllByRole('button', { name: 'Icon' }).at(-1)!
      expect(iconBtn.style.color).toBe('rgb(85, 144, 212)') // preset "blue"
      unmount()
    }
  })

  it('leaves the page-title icon untinted when no colour is set', async () => {
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, icon_color: null, shared_user_ids: [] })
    renderView()
    await screen.findByRole('button', { name: 'Change visibility' })
    const iconBtn = screen.getAllByRole('button', { name: 'Icon' }).at(-1)!
    expect(iconBtn.style.color).toBe('var(--text-dim)')
  })
})

describe('WikiView nested tree', () => {
  const parent = { ...page, id: 'parent', title: 'Bestiary', slug: 'bestiary' }
  const child = {
    ...page,
    id: 'child',
    title: 'Goblins',
    slug: 'goblins',
    parent_id: 'parent',
  }

  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    campaignsMock.listWikiPages.mockResolvedValue([parent, child])
    campaignsMock.getWikiPage.mockResolvedValue(parent)
    campaignsMock.updateWikiPage.mockResolvedValue(parent)
  })

  it('renders children under their parent and collapses/expands them', async () => {
    renderView()
    await screen.findByText('Bestiary')
    // Child is visible by default (expanded).
    expect(screen.getByText('Goblins')).toBeTruthy()

    // Collapsing the parent hides its child. The toggle is named for the page
    // and says its state once, through aria-expanded.
    const toggle = screen.getByRole('button', { name: 'Subpages of Bestiary' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(toggle)
    expect(screen.queryByText('Goblins')).toBeNull()
    expect(toggle).toHaveAttribute('aria-expanded', 'false')

    // Expanding brings it back.
    fireEvent.click(toggle)
    expect(screen.getByText('Goblins')).toBeTruthy()
  })

  it('remembers collapse state per browser across remounts', async () => {
    const { unmount } = renderView()
    await screen.findByText('Bestiary')

    // Collapse the parent, which persists to localStorage.
    fireEvent.click(screen.getByRole('button', { name: /^Subpages of / }))
    expect(screen.queryByText('Goblins')).toBeNull()
    expect(JSON.parse(localStorage.getItem('grimoire_wiki_collapsed_c1')!)).toContain('parent')

    // Remounting (e.g. navigating back) restores the collapsed state.
    unmount()
    renderView()
    await screen.findByText('Bestiary')
    expect(screen.queryByText('Goblins')).toBeNull()
  })

  it('creates a subpage under a parent via the row + button', async () => {
    renderView()
    await screen.findByText('Bestiary')
    // Each owner row has an "Add subpage" button; click the parent's.
    fireEvent.click(screen.getAllByRole('button', { name: /^Add a subpage to / })[0])
    // The editor's parent select defaults to the chosen parent.
    const select = (await screen.findByLabelText('Parent page')) as HTMLSelectElement
    expect(select.value).toBe('parent')
  })

  it('reorders siblings via drag-and-drop, persisting a new order', async () => {
    const a = { ...page, id: 'a', title: 'Alpha', slug: 'alpha', sort_order: 0 }
    const b = { ...page, id: 'b', title: 'Beta', slug: 'beta', sort_order: 1 }
    campaignsMock.listWikiPages.mockResolvedValue([a, b])
    campaignsMock.getWikiPage.mockResolvedValue(a)
    renderView()
    await screen.findByText('Alpha')

    // Drag Beta and drop it above Alpha (top third → "before").
    // "Alpha" also appears as the main-pane heading; the sidebar rows are the
    // draggable wrapper divs containing a link.
    const rowFor = (title: string) =>
      screen
        .getAllByText(title)
        .map((el) => el.closest('div[draggable]')!)
        .find(Boolean)
    const betaRow = rowFor('Beta')!
    const alphaRow = rowFor('Alpha')!
    fireEvent.dragStart(betaRow)
    alphaRow.getBoundingClientRect = () => ({ top: 0, height: 30 }) as DOMRect
    fireDragAt('dragOver', alphaRow, 2)
    fireDragAt('drop', alphaRow, 2)

    await waitFor(() => expect(campaigns.reorderWikiPages).toHaveBeenCalledWith('c1', ['b', 'a']))
  })

  it('nests a page when dropped on the middle of another row', async () => {
    const a = { ...page, id: 'a', title: 'Alpha', slug: 'alpha', sort_order: 0 }
    const b = { ...page, id: 'b', title: 'Beta', slug: 'beta', sort_order: 1 }
    campaignsMock.listWikiPages.mockResolvedValue([a, b])
    campaignsMock.getWikiPage.mockResolvedValue(a)
    renderView()
    await screen.findByText('Alpha')

    const rowFor = (title: string) =>
      screen
        .getAllByText(title)
        .map((el) => el.closest('div[draggable]')!)
        .find(Boolean)
    const betaRow = rowFor('Beta')!
    const alphaRow = rowFor('Alpha')!
    fireEvent.dragStart(betaRow)
    alphaRow.getBoundingClientRect = () => ({ top: 0, height: 30 }) as DOMRect
    fireDragAt('dragOver', alphaRow, 15)
    fireDragAt('drop', alphaRow, 15)

    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith('c1', 'b', { parent_id: 'a' })
    )
  })
})

describe('WikiView for screen readers', () => {
  const a = { ...page, id: 'a', title: 'Alpha', slug: 'alpha', sort_order: 0 }
  const b = { ...page, id: 'b', title: 'Beta', slug: 'beta', sort_order: 1 }

  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    campaignsMock.listWikiPages.mockResolvedValue([a, b])
    campaignsMock.getWikiPage.mockResolvedValue(a)
    campaignsMock.reorderWikiPages.mockResolvedValue(undefined)
  })

  it('is a named navigation landmark of lists, marking the open page', async () => {
    renderView()
    const tree = await screen.findByRole('navigation', { name: 'Pages' })
    await waitFor(() =>
      expect(within(tree).getByRole('link', { name: 'Alpha' })).toHaveAttribute(
        'aria-current',
        'page'
      )
    )
    expect(within(tree).getAllByRole('listitem')).toHaveLength(2)
    expect(within(tree).getByRole('link', { name: 'Beta' })).not.toHaveAttribute('aria-current')
  })

  it('moves a page among its siblings with Alt+arrow, and says so', async () => {
    renderView()
    const tree = await screen.findByRole('navigation', { name: 'Pages' })
    const beta = within(tree).getByRole('link', { name: 'Beta' })
    // The row explains the shortcut to a screen reader.
    expect(beta).toHaveAccessibleDescription(/Alt\+Up or Alt\+Down/)

    fireEvent.keyDown(beta, { key: 'ArrowUp', altKey: true })
    await waitFor(() => expect(campaigns.reorderWikiPages).toHaveBeenCalledWith('c1', ['b', 'a']))
    expect(await screen.findByText('Moved Beta to position 1 of 2')).toBeInTheDocument()
  })

  it('ignores a plain arrow key and a move past the end', async () => {
    renderView()
    const tree = await screen.findByRole('navigation', { name: 'Pages' })
    const beta = within(tree).getByRole('link', { name: 'Beta' })
    fireEvent.keyDown(beta, { key: 'ArrowUp' })
    fireEvent.keyDown(beta, { key: 'ArrowDown', altKey: true })
    expect(campaigns.reorderWikiPages).not.toHaveBeenCalled()
  })

  it("places the note's own headings under its title", async () => {
    campaignsMock.getWikiPage.mockResolvedValue({ ...a, body: '# Lore', backlinks: [] })
    renderView()
    // The note title is the h2; its body's "# Lore" continues at level 3.
    expect(await screen.findByRole('heading', { level: 2, name: 'Alpha' })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { level: 3, name: 'Lore' })).toBeInTheDocument()
  })

  it('labels the page search box', async () => {
    renderView()
    expect(await screen.findByRole('searchbox', { name: 'Search pages…' })).toBeInTheDocument()
  })
})

describe('WikiView markdown formatting toolbar', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
    campaignsMock.updateWikiPage.mockResolvedValue(page)
  })

  it('wraps the selection in bold markers when the Bold button is clicked', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))

    const textarea = (await screen.findByLabelText('Markdown')) as HTMLTextAreaElement
    textarea.setSelectionRange(8, 15) // "dragons"
    fireEvent.click(screen.getByRole('button', { name: 'Bold' }))
    expect(textarea.value).toBe('Here be **dragons**')
  })

  it('prefixes the current line for the Bullet list button', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))

    const textarea = (await screen.findByLabelText('Markdown')) as HTMLTextAreaElement
    textarea.setSelectionRange(0, 0)
    fireEvent.click(screen.getByRole('button', { name: 'Bullet list' }))
    expect(textarea.value).toBe('- Here be dragons')
  })
})

describe('WikiView audio "play all"', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    playQueue.mockClear()
  })

  const pageWithAudio = {
    ...page,
    body: 'Intro [[audio:a1]] middle [[audio:a2|Custom]] end',
  }

  it('shows a Play all button when the note embeds audio and queues them in order', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([pageWithAudio])
    campaignsMock.getWikiPage.mockResolvedValue(pageWithAudio)
    renderView()
    const playAll = await screen.findByRole('button', { name: /play all/i })
    fireEvent.click(playAll)
    expect(playQueue).toHaveBeenCalledTimes(1)
    expect(playQueue.mock.calls[0][0].map((t: { id: string }) => t.id)).toEqual(['a1', 'a2'])
  })

  it('reads an audio embed after an unclosed opener as its own embed', async () => {
    const body = '[[audio:draft [[audio:a3]] and [[audio:a4|see [this]]'
    campaignsMock.listWikiPages.mockResolvedValue([{ ...page, body }])
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, body })
    renderView()
    fireEvent.click(await screen.findByRole('button', { name: /play all/i }))
    expect(playQueue.mock.calls[0][0].map((t: { id: string }) => t.id)).toEqual(['a3', 'a4'])
  })

  it('does not show a Play all button when the note has no audio embeds', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
    renderView()
    await waitFor(() => screen.getByText('Dragons'))
    expect(screen.queryByTitle(/play all/i)).not.toBeInTheDocument()
  })

  it('shows Play all to a non-editor viewer when the note has audio', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([pageWithAudio])
    campaignsMock.getWikiPage.mockResolvedValue({ ...pageWithAudio, can_edit: false })
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    expect(await screen.findByRole('button', { name: /play all/i })).toBeInTheDocument()
  })
})

describe('WikiView create / delete / search', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
    campaignsMock.updateWikiPage.mockResolvedValue(page)
    campaignsMock.deleteWikiPage.mockResolvedValue({})
  })

  it('opens the page editor when New Page is clicked', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: /new page/i }))
    // The editor exposes a Markdown textarea.
    expect(await screen.findByLabelText('Markdown')).toBeInTheDocument()
  })

  it('deletes the open page after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderView()
    await screen.findByText('Here be dragons')
    // The page header has a delete (trash) button.
    // Fall back: click the trash button near the Edit button.
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }))
    // Re-open view, then delete.
    await screen.findByText('Here be dragons')
    const trash = screen.getAllByRole('button').find((b) => b.style.color === 'var(--danger)')!
    fireEvent.click(trash)
    await waitFor(() => expect(campaigns.deleteWikiPage).toHaveBeenCalledWith('c1', 'p1'))
    vi.mocked(window.confirm).mockRestore()
  })

  it('says so and keeps the note open when the delete fails', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const alertSpy = vi.spyOn(window, 'alert').mockImplementation(() => {})
    campaignsMock.deleteWikiPage.mockRejectedValue(new Error('Campaign is archived'))
    renderView()
    await screen.findByText('Here be dragons')

    fireEvent.click(screen.getByRole('button', { name: 'Delete: Dragons' }))

    await waitFor(() => expect(alertSpy).toHaveBeenCalledWith('Campaign is archived'))
    expect(screen.getByText('Here be dragons')).toBeInTheDocument()
    vi.mocked(window.confirm).mockRestore()
    alertSpy.mockRestore()
  })

  it('filters the page list by the search query', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([
      { ...page, id: 'p1', title: 'Dragons', slug: 'dragons' },
      { ...page, id: 'p2', title: 'Kobolds', slug: 'kobolds' },
    ])
    renderView()
    // Wait for both sidebar and the auto-opened Dragons pane to render.
    await screen.findByText('Kobolds')
    // The assertion below rests on the auto-opened page having rendered its
    // heading. That lands a tick after the sidebar (the note id round-trips
    // through the URL before the body is fetched), so wait for the heading
    // itself rather than inferring it from the sidebar row.
    await waitFor(() =>
      expect(screen.getAllByText('Dragons').some((n) => n.tagName === 'H2')).toBe(true)
    )
    fireEvent.change(screen.getByPlaceholderText(/search/i), { target: { value: 'kobold' } })
    // The non-matching sidebar entry is filtered out; Kobolds remains.
    expect(screen.getByText('Kobolds')).toBeInTheDocument()
    // "Dragons" remains only as the open page's title heading, not a list row.
    const dragonNodes = screen.getAllByText('Dragons')
    expect(dragonNodes.every((n) => n.tagName === 'H2')).toBe(true)
  })

  it('navigates to a page by clicking its sidebar link', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([
      { ...page, id: 'p1', title: 'Dragons', slug: 'dragons' },
      { ...page, id: 'p2', title: 'Kobolds', slug: 'kobolds' },
    ])
    campaignsMock.getWikiPage.mockImplementation((_c, id) =>
      Promise.resolve({ ...page, id, title: id === 'p2' ? 'Kobolds' : 'Dragons' })
    )
    renderView()
    await screen.findByText('Kobolds')
    campaignsMock.getWikiPage.mockClear()
    // Sidebar row is a <Link> — clicking it navigates (URL change triggers load).
    fireEvent.click(screen.getByRole('link', { name: 'Kobolds' }))
    await waitFor(() => expect(campaigns.getWikiPage).toHaveBeenCalledWith('c1', 'p2'))
  })
})

describe('WikiView tree row chrome', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.updateWikiPage.mockResolvedValue(page)
  })

  const renderRow = async (over = {}) => {
    const row = { ...page, ...over }
    campaignsMock.listWikiPages.mockResolvedValue([row])
    campaignsMock.getWikiPage.mockResolvedValue(row)
    renderView()
    return await screen.findByText(row.title)
  }

  // The plus button is hover-only so a long page list stays uncluttered. It
  // stays mounted (opacity 0) rather than unmounting, so rows don't reflow.
  it('reveals the add-subpage button only while the row is hovered', async () => {
    const title = await renderRow()
    const rowEl = title.closest('div')!
    const plus = screen.getByRole('button', { name: /^Add a subpage to / })
    expect(plus.style.opacity).toBe('0')

    fireEvent.mouseEnter(rowEl)
    expect(screen.getByRole('button', { name: /^Add a subpage to / }).style.opacity).toBe('1')

    fireEvent.mouseLeave(rowEl)
    expect(screen.getByRole('button', { name: /^Add a subpage to / }).style.opacity).toBe('0')
  })

  it('keeps the add-subpage button reachable by keyboard', async () => {
    const title = await renderRow()
    const plus = screen.getByRole('button', { name: /^Add a subpage to / })
    fireEvent.focus(plus)
    expect(screen.getByRole('button', { name: /^Add a subpage to / }).style.opacity).toBe('1')
    expect(title).toBeInTheDocument()
  })

  // Restricted pages read dimmer than public ones, so limited access is legible
  // without relying on the icon's colour.
  it('dims the title of a restricted page relative to a public one', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([
      { ...page, id: 'pub', title: 'Public page', visibility: 'group' },
      { ...page, id: 'sec', title: 'Secret page', visibility: 'gm' },
    ])
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, id: 'pub', visibility: 'group' })
    renderView()

    const publicTitle = await screen.findByRole('link', { name: 'Public page' })
    const secretTitle = screen.getByRole('link', { name: 'Secret page' })
    const opacityOf = (el: HTMLElement) => Number(el.style.opacity || '1')
    expect(opacityOf(secretTitle)).toBeLessThan(1)
    // The selected row keeps full contrast, so compare against an unselected one.
    expect(opacityOf(secretTitle)).toBeLessThan(opacityOf(publicTitle))
  })

  it('tints a read-only row icon with the stored colour', async () => {
    await renderRow({
      icon: 'castle',
      icon_color: 'red',
      can_edit: false,
      visibility: 'gm',
    })
    const tinted = [...document.querySelectorAll('svg')].some(
      (el) => el.style.color === 'rgb(224, 82, 82)' // preset "red"
    )
    expect(tinted).toBe(true)
  })

  it('changes visibility from the row glyph', async () => {
    const title = await renderRow({ visibility: 'gm' })
    const rowEl = title.closest('div')!
    fireEvent.mouseEnter(rowEl)
    const glyph = screen.getByRole('button', { name: /change visibility \(currently/i })
    fireEvent.click(glyph)
    fireEvent.click(screen.getByRole('menuitemradio', { name: /public/i }))
    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', {
        visibility: 'group',
        shared_user_ids: [],
        shared_write_user_ids: [],
      })
    )
  })
})

// Export lets a player take their own copy of the campaign with them, so it is
// not owner-gated. Import writes pages, so it stays owner-only and disappears
// once the campaign is archived.
describe('WikiView export and import affordances', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.exportWiki.mockResolvedValue({})
  })

  it('offers export to a non-owner member', async () => {
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await waitFor(() => expect(screen.getByText('Dragons')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: /^export$/i })).toBeInTheDocument()
  })

  // Issue #289: Export is one button opening a format menu, rather than a
  // download plus a second per-format button beside it.
  it('exports the format a member picks from the export menu', async () => {
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await waitFor(() => screen.getByText('Dragons'))
    fireEvent.click(screen.getByRole('button', { name: /^export$/i }))
    expect(campaigns.exportWiki).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('menuitem', { name: /single markdown file/i }))
    await waitFor(() => expect(campaigns.exportWiki).toHaveBeenCalledWith('c1', 'mdfile'))
  })

  it('no longer shows a separate JSON export button beside Export', async () => {
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await waitFor(() => screen.getByText('Dragons'))
    expect(screen.queryByRole('button', { name: /json/i })).not.toBeInTheDocument()
  })

  it('hides import from a non-owner', async () => {
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await waitFor(() => screen.getByText('Dragons'))
    expect(screen.queryByRole('button', { name: /^import$/i })).not.toBeInTheDocument()
  })

  it('offers import to the owner of an active campaign', async () => {
    renderView()
    await waitFor(() => screen.getByText('Dragons'))
    expect(screen.getByRole('button', { name: /^import$/i })).toBeInTheDocument()
  })

  it('keeps export but drops import once the campaign is archived', async () => {
    renderView({ campaign: { ...campaign, is_archived: true } })
    await waitFor(() => screen.getByText('Dragons'))
    expect(screen.getByRole('button', { name: /^export$/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^import$/i })).not.toBeInTheDocument()
  })
})

// Issue #288: the page tree scrolls in its own container so a long note can't
// drag it out of view, the import/export controls sit at the bottom of that
// column, and the tree's scroll position survives opening another note.
describe('WikiView sidebar scrolling', () => {
  const child = { ...page, id: 'p2', title: 'Goblins', body: 'Small and mean' }

  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page, child])
    campaignsMock.getWikiPage.mockImplementation((_c, id) =>
      Promise.resolve(id === 'p2' ? child : page)
    )
  })

  it('sizes the two-pane row to the remaining viewport height', async () => {
    const { container } = renderView()
    await screen.findByText('Goblins')
    // jsdom reports a 0 top and a 768px viewport, leaving 744 after the gap.
    expect((container.firstChild as HTMLElement).style.height).toBe('744px')
  })

  it('gives the page tree its own scroll container', async () => {
    renderView()
    await screen.findByText('Goblins')
    const tree = screen.getByTestId('wiki-page-tree')
    expect(tree.style.overflowY).toBe('auto')
    expect(tree.style.flex).toBe('1 1 auto')
  })

  it('scrolls the note pane separately from the tree', async () => {
    const { container } = renderView()
    await screen.findByText('Here be dragons')
    // The note's own pane is the row child that holds it — found by walking up
    // rather than by index, so inserting the divider doesn't break this.
    const notePane = Array.from((container.firstChild as HTMLElement).children).find((c) =>
      c.contains(screen.getByText('Here be dragons'))
    ) as HTMLElement
    expect(notePane).toBeDefined()
    expect(notePane.style.overflowY).toBe('auto')
    // Two independent scroll containers, so neither moves the other.
    expect(notePane.contains(screen.getByTestId('wiki-page-tree'))).toBe(false)
  })

  it('pins the import/export controls below the scrolling tree', async () => {
    renderView()
    await screen.findByText('Goblins')
    const tree = screen.getByTestId('wiki-page-tree')
    const footer = screen.getByRole('button', { name: /^export$/i }).closest('div')!.parentElement!
    expect(footer.style.flexShrink).toBe('0')
    // The footer is a sibling that follows the scroll area, not part of it.
    expect(tree.contains(footer)).toBe(false)
    expect(tree.nextElementSibling).toBe(footer)
  })

  it('keeps the tree scroll position when a different note is opened', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    const tree = screen.getByTestId('wiki-page-tree')
    tree.scrollTop = 120

    // Sidebar row is now a Link; clicking it updates the URL.
    fireEvent.click(screen.getByRole('link', { name: 'Goblins' }))
    await screen.findByText('Small and mean')

    // The scroll container survived the re-render rather than remounting, so
    // the list stays where the user left it.
    expect(screen.getByTestId('wiki-page-tree')).toBe(tree)
    expect(tree.scrollTop).toBe(120)
  })

  it('lets the drop-to-root zone cover the whole scroll area', async () => {
    renderView()
    await screen.findByText('Goblins')
    const dropZone = screen.getByTestId('wiki-page-tree').firstChild as HTMLElement
    expect(dropZone.style.minHeight).toBe('100%')
  })

  it('falls back to natural page flow when the viewport is too short', async () => {
    const original = window.innerHeight
    Object.defineProperty(window, 'innerHeight', { value: 200, configurable: true })
    try {
      const { container } = renderView()
      await screen.findByText('Goblins')
      expect((container.firstChild as HTMLElement).style.height).toBe('')
      expect(screen.getByTestId('wiki-page-tree').style.overflowY).toBe('')
    } finally {
      Object.defineProperty(window, 'innerHeight', { value: original, configurable: true })
    }
  })

  it('keeps the row sized while a page is being edited', async () => {
    const { container } = renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: /edit/i }))
    await screen.findByRole('textbox', { name: 'Markdown' })
    // Otherwise a long page tree scrolls the editor's Save button away (#1046).
    expect((container.firstChild as HTMLElement).style.height).toBe('744px')
  })
})

// The divider between the page list and the note can be dragged to widen or
// narrow the list, and the choice is kept for the session.
describe('WikiView resizable sidebar', () => {
  const sidebarOf = (container: HTMLElement) =>
    (container.firstChild as HTMLElement).children[0] as HTMLElement

  beforeEach(() => {
    vi.clearAllMocks()
    sessionStorage.clear()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
  })

  const dragDivider = (from: number, to: number) => {
    const handle = screen.getByRole('separator')
    fireEvent.pointerDown(handle, { clientX: from, button: 0, pointerId: 1 })
    fireEvent.pointerMove(handle, { clientX: to, pointerId: 1 })
    fireEvent.pointerUp(handle, { clientX: to, pointerId: 1 })
  }

  it('starts the page list at its default width', async () => {
    const { container } = renderView()
    await screen.findByText('Dragons')
    expect(sidebarOf(container).style.flex).toBe('0 0 240px')
  })

  it('widens the page list when the divider is dragged right', async () => {
    const { container } = renderView()
    await screen.findByText('Dragons')
    dragDivider(300, 400)
    expect(sidebarOf(container).style.flex).toBe('0 0 340px')
  })

  it('narrows the page list when the divider is dragged left', async () => {
    const { container } = renderView()
    await screen.findByText('Dragons')
    dragDivider(300, 240)
    expect(sidebarOf(container).style.flex).toBe('0 0 180px')
  })

  it('resizes from the keyboard as well as the mouse', async () => {
    const { container } = renderView()
    await screen.findByText('Dragons')
    fireEvent.keyDown(screen.getByRole('separator'), { key: 'ArrowRight' })
    expect(sidebarOf(container).style.flex).toBe('0 0 256px')
  })

  it('keeps the chosen width when another note is opened', async () => {
    const { container } = renderView()
    await screen.findByText('Dragons')
    dragDivider(300, 400)
    // Sidebar row is a Link now.
    fireEvent.click(screen.getByRole('link', { name: 'Dragons' }))
    await screen.findByText('Here be dragons')
    expect(sidebarOf(container).style.flex).toBe('0 0 340px')
  })

  it('restores the width from the session on a remount', async () => {
    const first = renderView()
    await screen.findByText('Dragons')
    dragDivider(300, 400)
    first.unmount()

    const { container } = renderView()
    await screen.findByText('Dragons')
    expect(sidebarOf(container).style.flex).toBe('0 0 340px')
  })

  it('keeps separate widths for different campaigns', async () => {
    const first = renderView()
    await screen.findByText('Dragons')
    dragDivider(300, 400)
    first.unmount()

    const { container } = renderView({ campaign: { ...campaign, id: 'c2' } })
    await screen.findByText('Dragons')
    expect(sidebarOf(container).style.flex).toBe('0 0 240px')
  })

  it('highlights the divider while it is being dragged', async () => {
    renderView()
    await screen.findByText('Dragons')
    const handle = screen.getByRole('separator')
    const line = handle.firstChild as HTMLElement
    expect(line.style.width).toBe('1px')
    fireEvent.pointerDown(handle, { clientX: 300, button: 0, pointerId: 1 })
    expect(line.style.width).toBe('2px')
    fireEvent.pointerUp(handle, { clientX: 300, pointerId: 1 })
    expect(line.style.width).toBe('1px')
  })
})

// Hovering a sidebar row re-renders WikiView. If a callback passed down to
// WikiMarkdown changes identity on that render, the memoized ReactMarkdown
// component map is rebuilt and every embed remounts — a book embed then loses
// the title it fetched and flashes the generic "Book" label until the refetch
// lands.
describe('WikiView embed stability across re-renders', () => {
  const withEmbed = {
    ...page,
    body: 'See [[book:b1]] for details.',
  }
  const other = { ...page, id: 'p2', title: 'Goblins', parent_id: null }

  beforeEach(() => {
    vi.clearAllMocks()
    apiGet.mockResolvedValue({ title: "Player's Handbook" })
    campaignsMock.listWikiPages.mockResolvedValue([withEmbed, other])
    campaignsMock.getWikiPage.mockResolvedValue(withEmbed)
  })

  it('keeps the resolved book title while sidebar rows are hovered', async () => {
    renderView()
    const title = await screen.findByText("Player's Handbook")

    // Hover across the rows, as a user scanning the list would.
    fireEvent.mouseEnter(screen.getByRole('link', { name: 'Goblins' }))
    fireEvent.mouseLeave(screen.getByRole('link', { name: 'Goblins' }))
    fireEvent.mouseEnter(screen.getByRole('link', { name: 'Dragons' }))

    // Same element throughout: the card never remounted, so the title never
    // fell back to the generic label.
    expect(screen.getByText("Player's Handbook")).toBe(title)
    expect(screen.queryByText('Book')).not.toBeInTheDocument()
  })

  it('does not refetch the book when a row is hovered', async () => {
    renderView()
    await screen.findByText("Player's Handbook")
    expect(apiGet).toHaveBeenCalledTimes(1)

    fireEvent.mouseEnter(screen.getByRole('link', { name: 'Goblins' }))
    fireEvent.mouseEnter(screen.getByRole('link', { name: 'Dragons' }))

    // A remount would re-run the effect and fetch again.
    expect(apiGet).toHaveBeenCalledTimes(1)
  })

  it('keeps the book title while the sidebar is resized', async () => {
    renderView()
    const title = await screen.findByText("Player's Handbook")
    const handle = screen.getByRole('separator')
    fireEvent.pointerDown(handle, { clientX: 300, button: 0, pointerId: 1 })
    fireEvent.pointerMove(handle, { clientX: 380, pointerId: 1 })
    fireEvent.pointerUp(handle, { clientX: 380, pointerId: 1 })

    expect(screen.getByText("Player's Handbook")).toBe(title)
    expect(apiGet).toHaveBeenCalledTimes(1)
  })
})

describe('WikiView community note templates', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
    campaignsMock.wikiTemplates.mockResolvedValue({
      templates: [
        {
          id: '5e-spell',
          name: 'Spell',
          system: 'D&D 5e',
          category: 'Spells',
          description: 'A 5e spell.',
        },
      ],
      campaign_system: '',
      downloads_enabled: true,
    })
  })

  it('offers a Templates button to the owner', async () => {
    renderView()
    expect(await screen.findByRole('button', { name: /Templates/ })).toBeTruthy()
  })

  it('hides Templates from a non-owner, as it writes pages', async () => {
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await screen.findByRole('link', { name: 'Dragons' })
    expect(screen.queryByRole('button', { name: /Templates/ })).toBeNull()
  })

  it('hides Templates on an archived campaign', async () => {
    render(
      <MemoryRouter>
        <WikiView campaign={{ ...campaign, is_archived: true }} isOwner />
      </MemoryRouter>
    )
    await screen.findByRole('link', { name: 'Dragons' })
    expect(screen.queryByRole('button', { name: /Templates/ })).toBeNull()
  })

  it('opens a template as an unsaved draft rather than creating the page', async () => {
    campaignsMock.getWikiTemplate.mockResolvedValue({
      id: '5e-spell',
      name: 'Spell',
      body: '*2nd-level transmutation*',
      defaults: { title: 'New Spell', icon: 'sparkles', visibility: 'group' },
    })

    renderView()
    fireEvent.click(await screen.findByRole('button', { name: /Templates/ }))
    await waitFor(() => expect(campaigns.wikiTemplates).toHaveBeenCalledWith('c1'))
    fireEvent.click(await screen.findByText('A 5e spell.'))

    // The editor opens pre-filled with the template's content...
    expect(await screen.findByDisplayValue('New Spell')).toBeTruthy()
    expect(screen.getByDisplayValue('*2nd-level transmutation*')).toBeTruthy()
    // ...but nothing has been written.
    expect(campaigns.createWikiPage).not.toHaveBeenCalled()
  })

  it('leaves no page behind when a template draft is cancelled', async () => {
    campaignsMock.getWikiTemplate.mockResolvedValue({
      id: '5e-spell',
      name: 'Spell',
      body: 'body',
      defaults: { title: 'New Spell' },
    })

    renderView()
    fireEvent.click(await screen.findByRole('button', { name: /Templates/ }))
    fireEvent.click(await screen.findByText('A 5e spell.'))
    await screen.findByDisplayValue('New Spell')

    fireEvent.click(screen.getByRole('button', { name: /Cancel/i }))
    await waitFor(() => expect(screen.queryByDisplayValue('New Spell')).toBeNull())
    expect(campaigns.createWikiPage).not.toHaveBeenCalled()
    expect(campaigns.deleteWikiPage).not.toHaveBeenCalled()
  })

  it('fills the editor when a template is picked with the editor already open', async () => {
    campaignsMock.getWikiTemplate.mockResolvedValue({
      id: '5e-spell',
      name: 'Spell',
      body: '*2nd-level transmutation*',
      defaults: { title: 'New Spell' },
    })

    renderView()
    // The order a GM hits on a fresh campaign: start a blank page first, then
    // reach for a template. The editor is already mounted at that point, so a
    // draft that only swaps the prop would never reach the fields.
    fireEvent.click(await screen.findByRole('button', { name: /New Page/i }))
    await screen.findByPlaceholderText(/Write in Markdown/i)

    fireEvent.click(screen.getByRole('button', { name: /Templates/ }))
    fireEvent.click(await screen.findByText('A 5e spell.'))

    expect(await screen.findByDisplayValue('*2nd-level transmutation*')).toBeTruthy()
    expect(screen.getByDisplayValue('New Spell')).toBeTruthy()
    expect(campaigns.createWikiPage).not.toHaveBeenCalled()
  })

  it('does not carry a template draft into a blank New Page', async () => {
    campaignsMock.getWikiTemplate.mockResolvedValue({
      id: '5e-spell',
      name: 'Spell',
      body: 'body',
      defaults: { title: 'New Spell' },
    })

    renderView()
    fireEvent.click(await screen.findByRole('button', { name: /Templates/ }))
    fireEvent.click(await screen.findByText('A 5e spell.'))
    await screen.findByDisplayValue('New Spell')
    fireEvent.click(screen.getByRole('button', { name: /Cancel/i }))

    fireEvent.click(await screen.findByRole('button', { name: /New Page/i }))
    await waitFor(() => expect(screen.queryByDisplayValue('New Spell')).toBeNull())
  })
})

// Per-user filtering and hiding: a player facing a wiki full of the GM's notes
// can narrow it to their own, or put individual notes away, without changing
// anything for anyone else (issue #232).
describe('WikiView filters and hiding', () => {
  const mine = {
    ...page,
    id: 'p1',
    title: 'Mine',
    is_mine: true,
    can_classify: true,
    can_delete: true,
  }
  const theirs = {
    ...page,
    id: 'p2',
    title: 'Theirs',
    slug: 'theirs',
    is_mine: false,
    can_classify: false,
    can_delete: false,
    visibility: 'group',
  }

  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([mine, theirs])
    campaignsMock.getWikiPage.mockResolvedValue(mine)
    campaignsMock.updateWikiPage.mockResolvedValue(mine)
    campaignsMock.hideWikiPage.mockResolvedValue({ ok: true })
    campaignsMock.unhideWikiPage.mockResolvedValue({ ok: true })
  })

  // The filters drive the request rather than filtering client-side, so the
  // tree always shows exactly what the server returned.
  it('asks the server for only the user’s own notes', async () => {
    renderView()
    await screen.findByText('Theirs')
    fireEvent.click(screen.getByRole('button', { name: /My notes/i }))
    await waitFor(() =>
      expect(campaigns.listWikiPages).toHaveBeenCalledWith('c1', {
        mine: true,
        includeHidden: false,
      })
    )
  })

  it('asks the server to include hidden notes', async () => {
    renderView()
    await screen.findByText('Theirs')
    fireEvent.click(screen.getByRole('button', { name: /Hidden/i }))
    await waitFor(() =>
      expect(campaigns.listWikiPages).toHaveBeenCalledWith('c1', {
        mine: false,
        includeHidden: true,
      })
    )
  })

  // Queries are scoped to the sidebar tree: the open note renders its own title
  // and its own hide button, so an unscoped lookup would be ambiguous.
  const treeRow = async (title: string) => {
    const tree = await screen.findByTestId('wiki-page-tree')
    const link = await within(tree).findByText(title)
    const row = link.closest('div')!
    fireEvent.mouseEnter(row)
    return row
  }

  it('hides a note from the row control', async () => {
    renderView()
    const row = await treeRow('Theirs')
    fireEvent.click(within(row).getByRole('button', { name: /^Hide: / }))
    await waitFor(() => expect(campaigns.hideWikiPage).toHaveBeenCalledWith('c1', 'p2'))
  })

  it('un-hides a note that is already hidden', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([mine, { ...theirs, is_hidden: true }])
    renderView()
    const row = await treeRow('Theirs')
    fireEvent.click(within(row).getByRole('button', { name: /^Unhide: / }))
    await waitFor(() => expect(campaigns.unhideWikiPage).toHaveBeenCalledWith('c1', 'p2'))
  })

  // Hiding is available on notes the user can neither edit nor delete — that is
  // the case it exists for.
  it('offers hiding on a note the user cannot delete', async () => {
    renderView()
    const row = await treeRow('Theirs')
    expect(within(row).getByRole('button', { name: /^Hide: / })).toBeTruthy()
  })

  // Hide and delete answer the same question and differ only in scope, so they
  // sit together in the header's action group — hide first, since it is the
  // reversible one and the one always available.
  // The sidebar rows carry their own hide control, so header lookups exclude
  // the tree.
  const headerButton = (name: string | RegExp) =>
    screen
      .getAllByRole('button', { name })
      .find((b) => !b.closest('[data-testid="wiki-page-tree"]'))

  it('places hide immediately left of delete in the page header', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([mine])
    campaignsMock.getWikiPage.mockResolvedValue(mine)
    renderView()
    await screen.findByText('Here be dragons')
    const hide = headerButton('Hide')!
    const del = headerButton(/^Delete/)!
    // Same container, and hide precedes delete in document order.
    expect(hide.parentElement).toBe(del.parentElement)
    expect(hide.compareDocumentPosition(del) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  // Delete is author-only; hide is not, so the group survives without it.
  it('still shows hide in the header when the user cannot delete', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([theirs])
    campaignsMock.getWikiPage.mockResolvedValue(theirs)
    renderView({ isOwner: false, campaign: { ...campaign, viewer_is_gm: false } })
    await screen.findByText('Here be dragons')
    expect(headerButton('Hide')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^Delete/ })).toBeNull()
  })

  // Subpages need write access to the parent, so a read-only note doesn't offer
  // it — while a public one does, which is what makes a shared knowledge base
  // work (issue #233).
  it('offers a subpage only on notes the user can write', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([
      theirs,
      { ...theirs, id: 'p4', title: 'ReadOnly', slug: 'read-only', can_edit: false },
    ])
    renderView()
    const writable = await treeRow('Theirs')
    expect(within(writable).getByRole('button', { name: /^Add a subpage to /i })).toBeTruthy()
    const readOnly = await treeRow('ReadOnly')
    expect(within(readOnly).queryByRole('button', { name: /^Add a subpage to /i })).toBeNull()
  })
})

describe('WikiView multiselect', () => {
  const mine = {
    ...page,
    id: 'p1',
    title: 'Mine',
    is_mine: true,
    can_classify: true,
    can_delete: true,
  }
  const theirs = {
    ...page,
    id: 'p2',
    title: 'Theirs',
    slug: 'theirs',
    is_mine: false,
    can_classify: false,
    can_delete: false,
    visibility: 'group',
  }

  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([mine, theirs])
    campaignsMock.getWikiPage.mockResolvedValue(mine)
    campaignsMock.deleteWikiPage.mockResolvedValue({})
    campaignsMock.hideWikiPage.mockResolvedValue({ ok: true })
  })

  const ctrlClick = (el: Element) => fireEvent.click(el, { ctrlKey: true })
  // Row titles are looked up inside the tree so the open note's own heading
  // doesn't make the query ambiguous.
  const treeTitle = async (title: string) => {
    const tree = await screen.findByTestId('wiki-page-tree')
    return within(tree).findByText(title)
  }

  // Desktop auto-opens the first note, so "Mine" is the open one throughout.
  it('selects rows on ctrl-click and reports the count', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    ctrlClick(await treeTitle('Theirs'))
    // The open note came along, so this is two rather than one.
    expect(await screen.findByText('2 notes selected')).toBeTruthy()
  })

  // The behaviour every file manager has: the highlighted row is part of the
  // selection, not something the modifier silently discards.
  it('keeps the open note in the selection', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    ctrlClick(await treeTitle('Theirs'))
    expect(await screen.findByText('2 notes selected')).toBeTruthy()

    // Confirm it is the open note that came along, by acting on the selection:
    // "Mine" is deletable and "Theirs" is not, so a mixed dialog proves both.
    fireEvent.click(screen.getByRole('button', { name: /Delete selected/i }))
    expect(await screen.findByText('Delete 1 note you created.')).toBeTruthy()
    expect(screen.getByText(/Hide 1 note you cannot delete\./)).toBeTruthy()
  })

  // Seeding applies only to the first click of a fresh selection; afterwards
  // ctrl-click is an ordinary toggle.
  it('deselects on a second ctrl-click without re-seeding', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    ctrlClick(await treeTitle('Theirs'))
    expect(await screen.findByText('2 notes selected')).toBeTruthy()
    ctrlClick(await treeTitle('Theirs'))
    expect(await screen.findByText('1 note selected')).toBeTruthy()
  })

  // The open note can be dropped from the selection like any other row.
  it('deselects the open note, leaving the rest selected', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    ctrlClick(await treeTitle('Theirs'))
    await screen.findByText('2 notes selected')
    ctrlClick(await treeTitle('Mine'))
    expect(await screen.findByText('1 note selected')).toBeTruthy()
  })

  // Seeding runs before the toggle, so ctrl-clicking the open note first
  // deselects it rather than starting a one-item selection. Same rule as any
  // other row, and independent of whether the `?note=` URL has committed.
  it('deselects the open note when it is the first ctrl-click', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    ctrlClick(await treeTitle('Mine'))
    expect(screen.queryByText(/notes? selected/)).toBeNull()
  })

  it('greys out Import and reveals the delete button while selecting', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    expect(screen.queryByRole('button', { name: /Delete selected/i })).toBeNull()
    // A row other than the open note, so this grows the selection rather than
    // deselecting.
    ctrlClick(await treeTitle('Theirs'))
    expect(await screen.findByRole('button', { name: /Delete selected/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Import/i })).toBeDisabled()
  })

  // The heart of the mixed-selection case: what the user may delete is deleted,
  // and what they may not is hidden instead — both stated up front.
  it('splits a mixed selection into deletes and hides', async () => {
    renderView()
    ctrlClick(await treeTitle('Mine'))
    ctrlClick(await treeTitle('Theirs'))
    fireEvent.click(screen.getByRole('button', { name: /Delete selected/i }))

    expect(await screen.findByText('Delete 1 note you created.')).toBeTruthy()
    expect(screen.getByText(/Hide 1 note you cannot delete\./)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Delete and hide' }))
    await waitFor(() => expect(campaigns.deleteWikiPage).toHaveBeenCalledWith('c1', 'p1'))
    expect(campaigns.hideWikiPage).toHaveBeenCalledWith('c1', 'p2')
    // The note the user could not delete is untouched on the server.
    expect(campaigns.deleteWikiPage).not.toHaveBeenCalledWith('c1', 'p2')
  })

  // A page the GM may delete without having written it (an empty stub) is
  // hidden by a bulk delete, which only promises to delete the user's own.
  it('hides rather than deletes a deletable note the user did not write', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([mine, { ...theirs, can_delete: true }])
    renderView()
    ctrlClick(await treeTitle('Mine'))
    ctrlClick(await treeTitle('Theirs'))
    fireEvent.click(screen.getByRole('button', { name: /Delete selected/i }))

    expect(await screen.findByText('Delete 1 note you created.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Delete and hide' }))
    await waitFor(() => expect(campaigns.hideWikiPage).toHaveBeenCalledWith('c1', 'p2'))
    expect(campaigns.deleteWikiPage).toHaveBeenCalledWith('c1', 'p1')
    expect(campaigns.deleteWikiPage).not.toHaveBeenCalledWith('c1', 'p2')
  })

  // One request per note, so a failure can land partway. What was done stays
  // done, the dialog says what went wrong, and confirming again finishes the rest.
  it('stops on a failed request, shows it, and carries on from there', async () => {
    campaignsMock.hideWikiPage.mockRejectedValueOnce(new Error('Not allowed'))
    renderView()
    ctrlClick(await treeTitle('Mine'))
    ctrlClick(await treeTitle('Theirs'))
    fireEvent.click(screen.getByRole('button', { name: /Delete selected/i }))
    // The server's list once "Mine" is gone.
    campaignsMock.listWikiPages.mockResolvedValue([theirs])
    fireEvent.click(await screen.findByRole('button', { name: 'Delete and hide' }))

    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Not allowed')
    expect(campaigns.deleteWikiPage).toHaveBeenCalledWith('c1', 'p1')
    // Only the note still to do is left in the dialog.
    expect(await within(dialog).findByText(/Hide 1 note you cannot delete\./)).toBeTruthy()
    expect(within(dialog).queryByText(/Delete 1 note/)).toBeNull()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Hide' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(campaigns.deleteWikiPage).toHaveBeenCalledTimes(1)
    expect(campaigns.hideWikiPage).toHaveBeenCalledTimes(2)
  })

  it('counts the children a hide would sweep along', async () => {
    const child = {
      ...theirs,
      id: 'p3',
      title: 'Child',
      slug: 'child',
      parent_id: 'p2',
    }
    campaignsMock.listWikiPages.mockResolvedValue([mine, theirs, child])
    renderView()
    ctrlClick(await treeTitle('Theirs'))
    fireEvent.click(screen.getByRole('button', { name: /Delete selected/i }))
    expect(await screen.findByText(/This also hides 1 child note\./)).toBeTruthy()
  })

  it('clears the selection on a plain click', async () => {
    renderView()
    await screen.findByText('Here be dragons')
    ctrlClick(await treeTitle('Theirs'))
    await screen.findByText('2 notes selected')
    fireEvent.click(await treeTitle('Theirs'))
    await waitFor(() => expect(screen.queryByText(/note selected/)).toBeNull())
  })
})

describe('WikiView page list failure', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.getWikiPage.mockResolvedValue(page)
  })

  it('says the list could not load instead of spinning, and retries', async () => {
    campaignsMock.listWikiPages.mockRejectedValueOnce(new Error('offline'))
    renderView()
    expect(await screen.findByRole('alert')).toHaveTextContent('This could not be loaded.')

    campaignsMock.listWikiPages.mockResolvedValue([page])
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Here be dragons')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('WikiView map pages', () => {
  const mapPage = {
    ...page,
    id: 'map1',
    title: 'Sword Coast',
    slug: 'sword-coast',
    page_type: 'map',
    body: '',
    map: { source: 'library', id: 'm1', name: 'coast.png', has_thumbnail: false },
    pins: [
      {
        id: 'pin1',
        x: 0.4,
        y: 0.6,
        label: '',
        target_page_id: 'p1',
        target_title: 'Dragons',
        visibility: 'page',
        sort_order: 0,
        can_edit: true,
      },
    ],
  }

  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([mapPage, page])
  })

  it('shows the map, its pins, and no empty text box', async () => {
    campaignsMock.getWikiPage.mockResolvedValue(mapPage)
    renderView()
    const region = await screen.findByRole('region', { name: 'Map' })
    expect(within(region).getByRole('link', { name: 'Dragons' })).toHaveAttribute(
      'href',
      '/campaigns/c1/notes?note=p1'
    )
    expect(screen.queryByText('Here be dragons')).not.toBeInTheDocument()
  })

  it('says when a backlink is a pin', async () => {
    campaignsMock.getWikiPage.mockResolvedValue({
      ...page,
      backlinks: [{ id: 'map1', title: 'Sword Coast', slug: 'sword-coast', via_pin: true }],
    })
    renderView()
    expect(await screen.findByRole('link', { name: 'Pinned on Sword Coast' })).toHaveAttribute(
      'href',
      '/campaigns/c1/notes?note=map1'
    )
  })

  it('starts a map page from its own button', async () => {
    campaignsMock.getWikiPage.mockResolvedValue(page)
    campaignsMock.createWikiPage.mockResolvedValue({ id: 'new' })
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: 'New map page' }))
    expect(screen.getByText('No map chosen')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Page title' }), {
      target: { value: 'Region' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ title: 'Region', page_type: 'map' })
      )
    )
  })
})

// Issue #1046: unsaved notes kept in the browser are pointed out, not left to
// be found by whoever happens to press Edit.
describe('WikiView unsaved notes', () => {
  const draft = (pageId: string | null) =>
    writeDraft(draftKey(null, 'c1', pageId), {
      fields: { ...pageFields(null), title: 'Session 4', body: 'Lost words' },
      pageType: 'note',
      savedAt: 0,
      updatedAt: null,
    })

  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
  })

  it('offers the open page its draft', async () => {
    draft('p1')
    renderView()
    expect(await screen.findByText('You have unsaved changes to this page.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByText('Lost words')).toBeInTheDocument()
  })

  it('offers a new page that was never saved', async () => {
    draft(null)
    renderView()
    expect(await screen.findByText('You have an unsaved new page.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Restore draft' }))
    expect(await screen.findByLabelText('Markdown')).toHaveValue('Lost words')
  })

  it('asks before New Page closes an edit that would not be saved', async () => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, visibility: 'group' })
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: /edit/i }))
    fireEvent.change(await screen.findByLabelText('Markdown'), { target: { value: 'New' } })
    fireEvent.click(screen.getByRole('button', { name: /new page/i }))
    expect(ask).toHaveBeenCalled()
    expect(screen.getByLabelText('Markdown')).toHaveValue('New')
    ask.mockRestore()
  })

  it('lists a new page as soon as it is saved, with the editor still open', async () => {
    campaignsMock.createWikiPage.mockResolvedValue({ id: 'p2', updated_at: 't' })
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: /new page/i }))
    const title = await screen.findByLabelText('Page title')
    fireEvent.change(title, { target: { value: 'Session 5' } })
    campaignsMock.listWikiPages.mockResolvedValue([page, { ...page, id: 'p2', title: 'Session 5' }])
    fireEvent.keyDown(title, { key: 's', metaKey: true })
    expect(await screen.findByRole('link', { name: 'Session 5' })).toBeInTheDocument()
    expect(screen.getByLabelText('Page title')).toHaveValue('Session 5')

    // Its own link closes the editor, so that asks about what isn't saved.
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const level = screen.getByLabelText('Visibility')
    fireEvent.change(level, { target: { value: 'group' } })
    fireEvent.click(screen.getByRole('link', { name: 'Session 5' }))
    expect(ask).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('Page title')).toBeInTheDocument()
    fireEvent.change(level, { target: { value: 'gm' } })
    ask.mockRestore()

    // Saved by hand, so there is nothing for Cancel to undo.
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByLabelText('Page title')).toBeNull())
    expect(campaigns.deleteWikiPage).not.toHaveBeenCalled()
    expect(screen.getByRole('link', { name: 'Session 5' })).toHaveAttribute('aria-current', 'page')
  })

  it('does not pull the user back when the page is saved as they leave', async () => {
    setAccessToken('token')
    campaignsMock.createWikiPage.mockResolvedValue({ id: 'p2', updated_at: 't' })
    render(
      <MemoryRouter initialEntries={['/notes']}>
        <Link to="/library">Library</Link>
        <Routes>
          <Route path="/notes" element={<WikiView campaign={campaign} isOwner />} />
          <Route path="/library" element={<p>The library</p>} />
        </Routes>
      </MemoryRouter>
    )
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: /new page/i }))
    fireEvent.change(await screen.findByLabelText('Markdown'), { target: { value: 'Notes' } })
    campaignsMock.listWikiPages.mockClear()
    fireEvent.click(screen.getByRole('link', { name: 'Library' }))
    await waitFor(() => expect(campaigns.listWikiPages).toHaveBeenCalled())
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    expect(campaigns.createWikiPage).toHaveBeenCalledTimes(1)
    expect(screen.getByText('The library')).toBeInTheDocument()
    setAccessToken(null)
  })
})

describe('WikiView history and trash', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
  })

  it("restores a version from the note's history and reloads the note", async () => {
    campaignsMock.wikiHistory.mockResolvedValue({
      page_id: 'p1',
      can_restore: true,
      revisions: [
        {
          id: 'r1',
          title: 'Dragons',
          edited_by_name: 'gm',
          updated_at: '2026-11-01T09:00:00',
          is_current: false,
        },
      ],
    })
    campaignsMock.wikiRevision.mockResolvedValue({
      id: 'r1',
      page_id: 'p1',
      title: 'Dragons',
      body: 'Here be wyverns',
    })
    campaignsMock.restoreWikiRevision.mockResolvedValue(page)
    renderView()
    await screen.findByText('Here be dragons')
    fireEvent.click(screen.getByRole('button', { name: 'History' }))
    expect(await screen.findByRole('dialog', { name: 'History of "Dragons"' })).toBeTruthy()
    campaignsMock.getWikiPage.mockResolvedValue({ ...page, body: 'Here be wyverns' })
    fireEvent.click(await screen.findByRole('button', { name: /Restore this version/ }))
    expect(await screen.findByText('Here be wyverns')).toBeTruthy()
    expect(campaigns.restoreWikiRevision).toHaveBeenCalledWith('c1', 'p1', 'r1')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('restores a page from the trash and opens it', async () => {
    campaignsMock.wikiTrash.mockResolvedValue([
      {
        id: 'p9',
        title: 'Lost notes',
        page_type: 'note',
        deleted_by_name: 'gm',
        deleted_at: '2026-12-01T10:00:00',
        expires_at: '2026-12-31T10:00:00',
        can_restore: true,
        can_purge: true,
      },
    ])
    campaignsMock.restoreWikiTrash.mockResolvedValue({})
    renderView()
    await screen.findByText('Here be dragons')
    const restored = { ...page, id: 'p9', title: 'Lost notes', body: 'Found again' }
    campaignsMock.listWikiPages.mockResolvedValue([page, restored])
    campaignsMock.getWikiPage.mockImplementation((_c: string, id: string) =>
      Promise.resolve(id === 'p9' ? restored : page)
    )
    fireEvent.click(screen.getByRole('button', { name: /Trash/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Restore: Lost notes' }))
    // Back in the wiki, and open.
    expect(await screen.findByText('Found again')).toBeTruthy()
    expect(campaigns.restoreWikiTrash).toHaveBeenCalledWith('c1', 'p9')
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('WikiView keeping the screen awake', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('holds the screen on while a note is open', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
    renderView()
    await screen.findByText('Here be dragons')
    expect(keepAwake).toHaveBeenLastCalledWith(true)
  })

  it('lets it sleep on the page list alone', async () => {
    campaignsMock.listWikiPages.mockResolvedValue([])
    renderView()
    expect(await screen.findByText(/Select a page/i)).toBeTruthy()
    expect(keepAwake).toHaveBeenLastCalledWith(false)
    expect(keepAwake).not.toHaveBeenCalledWith(true)
  })
})

describe('WikiView in a locked campaign', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.listWikiPages.mockResolvedValue([page])
    campaignsMock.getWikiPage.mockResolvedValue(page)
  })

  it.each([
    [false, 1],
    [true, 0],
  ])('offers new pages unless it is locked (%s)', async (locked, count) => {
    renderView({ campaign: { ...campaign, locked } })
    await screen.findByText('Here be dragons')
    expect(screen.queryAllByRole('button', { name: 'New Page' })).toHaveLength(count)
    expect(screen.queryAllByRole('button', { name: 'New map page' })).toHaveLength(count)
    expect(screen.getByRole('searchbox')).toBeInTheDocument()
  })
})
