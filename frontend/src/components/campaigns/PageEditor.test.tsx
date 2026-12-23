import type { ComponentProps } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import PageEditor from './PageEditor'

vi.mock('../../api', () => ({
  campaigns: {
    createWikiPage: vi.fn(),
    updateWikiPage: vi.fn(),
    wikiTitles: vi.fn(),
    fileUrl: (cid: string, id: string) => `/api/campaigns/${cid}/files/${id}`,
  },
  imageSources: { thumbUrl: vi.fn() },
  mediaUrl: (path: string, params: Record<string, unknown> = {}) =>
    `/api${path}?${new URLSearchParams(params as Record<string, string>)}`,
}))
vi.mock('./WikiMarkdown', () => ({
  default: ({ body }: ComponentProps<typeof import('./WikiMarkdown').default>) => (
    <div data-testid="preview">{body}</div>
  ),
}))
// The picker has its own tests; here it just hands back a choice.
vi.mock('./wikiMap/MapPicker', () => ({
  default: ({ onPick }: ComponentProps<typeof import('./wikiMap/MapPicker').default>) => (
    <button onClick={() => onPick({ map_id: 'm1' }, 'coast.png')}>pick-map-stub</button>
  ),
}))
vi.mock('./GrimoireEmbedPicker', () => ({
  default: ({ onInsert }: ComponentProps<typeof import('./GrimoireEmbedPicker').default>) => (
    <button onClick={() => onInsert('[[book:1]]')}>insert-embed-stub</button>
  ),
}))

import { campaigns, type Schema } from '../../api'

// The api module is mocked above; reach its helpers as plain vi.fn()s.
const campaignsMock = campaigns as unknown as Record<keyof typeof campaigns, Mock>

const campaign = {
  id: 'c1',
  name: 'Test',
  is_gm_campaign: true,
  viewer_is_gm: true,
  gms: [{ user_id: 'u1', display_name: 'gm' }],
  members: [
    { user_id: 'u1', is_owner: true, username: 'gm' },
    { user_id: 'u2', is_owner: false, username: 'alice' },
  ],
} as unknown as Schema<'CampaignOut'>
// The same campaign as one of its players sees it.
const asPlayer = { isOwner: false, campaign: { ...campaign, viewer_is_gm: false } }

const existing = {
  id: 'p1',
  title: 'Dragons',
  body: 'Here be dragons',
  visibility: 'gm',
  parent_id: null,
  icon: 'castle',
  icon_color: 'red',
  shared_user_ids: [],
}

// Payload shape of GET /campaigns/:id/wiki/titles.
const LINK_TARGETS = [
  {
    id: 'p1',
    title: 'Boblin the Goblin',
    slug: 'boblin-the-goblin',
    ambiguous: false,
    headings: [{ text: 'Loot', level: 2 }],
  },
  { id: 'p2', title: 'Castle Ruins', slug: 'castle-ruins', ambiguous: false, headings: [] },
  { id: 'p3', title: 'Ancient Ruins', slug: 'ancient-ruins', ambiguous: true, headings: [] },
  { id: 'p4', title: 'ancient ruins', slug: 'ancient-ruins-2', ambiguous: true, headings: [] },
]

const renderEditor = (props = {}) =>
  render(
    <PageEditor
      campaign={campaign}
      isOwner
      page={null}
      allPages={[]}
      onSaved={vi.fn()}
      onCancel={vi.fn()}
      {...props}
    />
  )

beforeEach(() => {
  vi.clearAllMocks()
  campaignsMock.createWikiPage.mockResolvedValue({ id: 'new' })
  campaignsMock.updateWikiPage.mockResolvedValue({ id: 'p1' })
  campaignsMock.wikiTitles.mockResolvedValue(LINK_TARGETS)
})

describe('PageEditor', () => {
  it('creates a new page with the entered title and body', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    renderEditor({ onSaved })

    await user.type(screen.getByLabelText('Page title'), 'The Tavern')
    await user.type(screen.getByLabelText('Markdown'), 'A cozy inn.')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ title: 'The Tavern', body: 'A cozy inn.' })
      )
    )
    expect(onSaved).toHaveBeenCalledWith({ id: 'new' })
  })

  it('falls back to "Untitled" when the title is blank', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ title: 'Untitled' })
      )
    )
  })

  it('updates an existing page and preserves its icon and tint', async () => {
    const user = userEvent.setup()
    renderEditor({ page: existing, allPages: [existing] })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith(
        'c1',
        'p1',
        expect.objectContaining({ icon: 'castle', icon_color: 'red' })
      )
    )
  })

  it('saves an icon and colour chosen from the picker', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.click(screen.getByRole('button', { name: 'Icon' }))
    const dialog = screen.getByRole('dialog', { name: 'Icon' })
    // The popover stays open after picking an icon, so the colour is one more
    // click away rather than requiring a reopen.
    await user.click(within(dialog).getByRole('button', { name: 'swords' }))
    await user.click(within(dialog).getByRole('button', { name: 'Purple' }))

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ icon: 'swords', icon_color: 'purple' })
      )
    )
  })

  it('sends the share list only for members visibility', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.selectOptions(screen.getByLabelText('Visibility'), 'members')
    await user.click(screen.getByRole('checkbox', { name: 'Read access for alice' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({
          visibility: 'members',
          shared_user_ids: ['u2'],
          shared_write_user_ids: [],
        })
      )
    )
  })

  // Granting write also grants read, so the member lands in both lists.
  it('sends a write grant in both share lists', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.selectOptions(screen.getByLabelText('Visibility'), 'members')
    await user.click(screen.getByRole('checkbox', { name: 'Write access for alice' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({
          visibility: 'members',
          shared_user_ids: ['u2'],
          shared_write_user_ids: ['u2'],
        })
      )
    )
  })

  // Resending unchanged classification on an ordinary body edit is what locked
  // non-authors out of pages they may edit (#386), so it travels only on change.
  it('omits visibility and share lists when they did not change', async () => {
    const user = userEvent.setup()
    renderEditor({
      page: {
        ...existing,
        is_mine: false,
        can_classify: false,
        visibility: 'group',
        created_by_id: 'u1',
      },
    })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campaigns.updateWikiPage).toHaveBeenCalled())
    const payload = campaignsMock.updateWikiPage.mock.calls[0][2]
    expect(payload).not.toHaveProperty('visibility')
    expect(payload).not.toHaveProperty('shared_user_ids')
    expect(payload).not.toHaveProperty('shared_write_user_ids')
    // The body edit itself still goes through.
    expect(payload).toMatchObject({ title: 'Dragons' })
  })

  it('omits parent_id when the nesting did not change', async () => {
    const user = userEvent.setup()
    renderEditor({ page: { ...existing, parent_id: 'p9' } })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campaigns.updateWikiPage).toHaveBeenCalled())
    expect(campaignsMock.updateWikiPage.mock.calls[0][2]).not.toHaveProperty('parent_id')
  })

  // The same rule applies to the author: only a real change is sent.
  it('sends the share list when the author actually changes it', async () => {
    const user = userEvent.setup()
    renderEditor({
      page: { ...existing, visibility: 'members', shared_user_ids: [], shared_write_user_ids: [] },
    })
    await user.click(screen.getByRole('checkbox', { name: 'Read access for alice' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campaigns.updateWikiPage).toHaveBeenCalled())
    const payload = campaignsMock.updateWikiPage.mock.calls[0][2]
    expect(payload.shared_user_ids).toEqual(['u2'])
    // Visibility was untouched, so it stays out of the payload.
    expect(payload).not.toHaveProperty('visibility')
  })

  it('clears the share list when visibility moves away from members', async () => {
    const user = userEvent.setup()
    renderEditor({ page: { ...existing, visibility: 'members', shared_user_ids: ['u2'] } })
    await user.selectOptions(screen.getByLabelText('Visibility'), 'group')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.updateWikiPage).toHaveBeenCalledWith(
        'c1',
        'p1',
        expect.objectContaining({ visibility: 'group', shared_user_ids: [] })
      )
    )
  })

  // A player writing their own note gets the full set of levels; the
  // author-only one is worded for them (issue #232).
  it('offers a non-owner every visibility level on a new page', () => {
    renderEditor(asPlayer)
    const select = screen.getByLabelText('Visibility')
    expect(select).toBeEnabled()
    const options = within(select)
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(options).toEqual(['Self only', 'Me and the GM', 'Public', 'Private'])
  })

  // Editing someone else's page is allowed on a public page, but classifying
  // it is not — that stays with the author.
  it('disables the visibility control on a page the user did not author', () => {
    renderEditor({ ...asPlayer, page: { ...existing, is_mine: false, can_classify: false } })
    expect(screen.getByLabelText('Visibility')).toBeDisabled()
  })

  // The GM on a page whose author is gone: not theirs, but theirs to classify.
  it('enables the visibility control when the server says the user may classify', () => {
    renderEditor({ isOwner: true, page: { ...existing, is_mine: false, can_classify: true } })
    expect(screen.getByLabelText('Visibility')).not.toBeDisabled()
  })

  // A personal campaign has one viewer, so there is nothing to classify
  // against — the control is absent rather than disabled.
  it('hides the visibility control in a personal campaign', () => {
    renderEditor({ campaign: { ...campaign, is_gm_campaign: false } })
    expect(screen.queryByLabelText('Visibility')).toBeNull()
    // The other toolbar controls are unaffected.
    expect(screen.getByLabelText('Parent page')).toBeInTheDocument()
  })

  it('saves a personal-campaign page as author-only', async () => {
    const user = userEvent.setup()
    renderEditor({ campaign: { ...campaign, is_gm_campaign: false } })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaigns.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ visibility: 'gm', shared_user_ids: [] })
      )
    )
  })

  // ||secrets|| hide text from players, so the tool is the GM's on every page —
  // it is keyed on campaign ownership, not on who authored the page. A player
  // must never be offered it, including on a note of their own.
  it('offers the GM secret button to the owner only', () => {
    renderEditor()
    expect(screen.getByRole('button', { name: /GM secret/i })).toBeTruthy()
  })

  it('offers a second button for a secret all the GMs read, where there are several', async () => {
    const user = userEvent.setup()
    const gms = [...campaign.gms, { user_id: 'u3', display_name: 'Dana' }]
    renderEditor({ campaign: { ...campaign, gms } })
    expect(screen.getByRole('button', { name: 'My secret' })).toBeInTheDocument()
    const body = screen.getByLabelText('Markdown') as HTMLTextAreaElement
    await user.clear(body)
    await user.type(body, 'the duke')
    body.setSelectionRange(0, body.value.length)
    await user.click(screen.getByRole('button', { name: 'Secret for all GMs' }))
    expect(body).toHaveValue('||@gms the duke||')
  })

  it('withholds the GM secret button from a player, even on their own page', () => {
    renderEditor({ ...asPlayer, page: { ...existing, is_mine: true, can_classify: true } })
    expect(screen.queryByRole('button', { name: /GM secret/i })).toBeNull()
  })

  it('excludes the page and its descendants from the parent options', () => {
    const child = { id: 'child', title: 'Child', parent_id: 'p1', slug: 'child' }
    const other = { id: 'other', title: 'Other', parent_id: null, slug: 'other' }
    renderEditor({ page: existing, allPages: [existing, child, other] })
    const options = within(screen.getByLabelText('Parent page'))
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(options).toContain('Other')
    expect(options).not.toContain('Dragons')
    expect(options).not.toContain('Child')
  })

  it('wraps the selection with the bold button', async () => {
    const user = userEvent.setup()
    renderEditor()
    const body = screen.getByLabelText('Markdown') as HTMLTextAreaElement
    await user.type(body, 'word')
    body.setSelectionRange(0, 4)
    await user.click(screen.getByRole('button', { name: 'Bold' }))
    expect(body).toHaveValue('**word**')
  })

  it('prefixes lines with the quote button, and toggles them back off', async () => {
    const user = userEvent.setup()
    renderEditor()
    const body = screen.getByLabelText('Markdown') as HTMLTextAreaElement
    await user.type(body, 'line')
    await user.click(screen.getByRole('button', { name: 'Quote' }))
    expect(body).toHaveValue('> line')
    await user.click(screen.getByRole('button', { name: 'Quote' }))
    expect(body).toHaveValue('line')
  })

  it('toggles the live preview pane', async () => {
    const user = userEvent.setup()
    renderEditor()
    expect(screen.queryByTestId('preview')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(screen.getByTestId('preview')).toBeInTheDocument()
  })

  it('inserts an embed token from the picker', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.click(screen.getByRole('button', { name: /embed/i }))
    await user.click(screen.getByRole('button', { name: 'insert-embed-stub' }))
    expect(screen.getByLabelText('Markdown')).toHaveValue('[[book:1]]')
  })

  it('surfaces a save error and stays open', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    campaignsMock.createWikiPage.mockRejectedValue(new Error('Server exploded'))
    renderEditor({ onSaved })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Server exploded')).toBeInTheDocument()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('cancels without saving', async () => {
    const user = userEvent.setup()
    const onCancel = vi.fn()
    renderEditor({ onCancel })
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onCancel).toHaveBeenCalled()
    expect(campaigns.createWikiPage).not.toHaveBeenCalled()
  })
})

describe('PageEditor [[link]] autocomplete', () => {
  // Type into the body textarea. userEvent reads "[" as the start of its
  // special-key syntax, so brackets are doubled to type them literally.
  const typeBody = async (user: UserEvent, text: string) => {
    const body = screen.getByLabelText('Markdown') as HTMLTextAreaElement
    await user.click(body)
    await user.type(body, text.replace(/\[/g, '[['))
    return body
  }

  // The suggestion dropdown, or null when it isn't showing. Scoped to the
  // listbox because the visibility/parent <select>s also expose role="option".
  const listbox = () => screen.queryByRole('listbox', { name: 'Page suggestions' })
  const options = () => (listbox() ? within(listbox()!).getAllByRole('option') : [])
  const findOption = async (name: string | RegExp) =>
    within(await screen.findByRole('listbox', { name: 'Page suggestions' })).findByRole('option', {
      name,
    })

  it('suggests pages once [[ is typed', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalledWith('c1'))
    await typeBody(user, 'see [[Bob')
    expect(await findOption('Boblin the Goblin')).toBeTruthy()
  })

  it('points the textarea at the highlighted suggestion, focus staying in it', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, 'see [[Bob')
    const option = await findOption('Boblin the Goblin')
    expect(body).toHaveAttribute('aria-controls', listbox()!.id)
    expect(body).toHaveAttribute('aria-activedescendant', option.id)
    expect(option).toHaveAttribute('aria-selected', 'true')
    // The count is announced, since focus never moves to the list.
    expect(screen.getByText(/Page suggestions: \d/)).toBeInTheDocument()
  })

  it('matches a word in the middle of a title', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    await typeBody(user, '[[gob')
    expect(await findOption('Boblin the Goblin')).toBeTruthy()
  })

  it('inserts the completed link on click', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, 'see [[Bob')
    await user.click(await findOption('Boblin the Goblin'))
    expect(body.value).toBe('see [[Boblin the Goblin]]')
  })

  it('reuses an existing "]]" instead of doubling it', async () => {
    // The Link page button inserts an empty "[[]]" pair and puts the caret
    // between the brackets; completing there must not leave "]]]]".
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = screen.getByLabelText('Markdown') as HTMLTextAreaElement
    await user.click(screen.getByRole('button', { name: /Link page/ }))

    // The button defers its caret placement and dropdown open into a
    // requestAnimationFrame, which jsdom backs with a ~16ms timer. Typing
    // straight away races that frame: on a loaded machine the caret is not yet
    // between the brackets and the keystrokes are dropped, so the option below
    // never appears. The dropdown opening on the empty query is the signal that
    // the frame has run.
    await screen.findByRole('listbox', { name: 'Page suggestions' })

    await user.keyboard('Bob')
    await user.click(await findOption('Boblin the Goblin'))
    expect(body.value).toBe('[[Boblin the Goblin]]')
  })

  it('keeps trailing text after a reused "]]" intact', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, 'see [[Bob]] here')
    // Put the caret back inside the still-open link, before its "]]".
    body.setSelectionRange(9, 9)
    await user.keyboard('l')
    await user.click(await findOption('Boblin the Goblin'))
    expect(body.value).toBe('see [[Boblin the Goblin]] here')
  })

  it('still adds "]]" when the link is unclosed', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, 'see [[Bob and more')
    body.setSelectionRange(9, 9)
    await user.keyboard('l')
    await user.click(await findOption('Boblin the Goblin'))
    expect(body.value).toBe('see [[Boblin the Goblin]] and more')
  })

  it('inserts a heading link when a heading row is chosen', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, '[[Loot')
    await user.click(await findOption(/Loot/))
    expect(body.value).toBe('[[Boblin the Goblin:#Loot]]')
  })

  it('adds the :id- disambiguator only for an ambiguous title', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, '[[Ancient')
    await user.click(await findOption('Ancient Ruins'))
    expect(body.value).toBe('[[Ancient Ruins:id-p3]]')
  })

  it('accepts the highlighted match on Enter', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, '[[Castle')
    await findOption(/Castle Ruins/)
    await user.keyboard('{Enter}')
    expect(body.value).toBe('[[Castle Ruins]]')
  })

  it('moves the highlight with the arrow keys', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    const body = await typeBody(user, '[[Boblin')
    await findOption('Boblin the Goblin')
    // Two rows: the page itself and its "Loot" heading.
    await user.keyboard('{ArrowDown}{Enter}')
    expect(body.value).toBe('[[Boblin the Goblin:#Loot]]')
  })

  it('dismisses the dropdown on Escape', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    await typeBody(user, '[[Bob')
    await findOption('Boblin the Goblin')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(listbox()).toBeNull())
  })

  it('closes the dropdown once the link is closed', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    await typeBody(user, '[[Bob]]')
    await waitFor(() => expect(listbox()).toBeNull())
  })

  it('shows no dropdown outside a [[ link', async () => {
    const user = userEvent.setup()
    renderEditor()
    await waitFor(() => expect(campaigns.wikiTitles).toHaveBeenCalled())
    await typeBody(user, 'just prose')
    expect(listbox()).toBeNull()
  })

  it('stays usable when the titles lookup fails', async () => {
    campaignsMock.wikiTitles.mockRejectedValue(new Error('nope'))
    const user = userEvent.setup()
    renderEditor()
    const body = await typeBody(user, '[[Bob')
    expect(body.value).toBe('[[Bob')
    expect(options()).toEqual([])
  })
})

// Issue #293: the editor should fill the viewport, scroll the editing surface
// internally, and keep Save/Cancel reachable without scrolling.
describe('PageEditor viewport fill', () => {
  it('sizes its root to the remaining viewport height', () => {
    const { container } = renderEditor()
    // jsdom reports a 0 top and a 768px viewport, leaving 744 after the gap.
    expect((container.firstChild as HTMLElement).style.height).toBe('744px')
  })

  it('lets the editor row take the leftover space while the buttons stay fixed', () => {
    const { container } = renderEditor()
    const rows = Array.from((container.firstChild as HTMLElement).children) as HTMLElement[]
    // The markdown/preview row is the only one allowed to grow.
    const growing = rows.filter((r) => r.style.flex === '1 1 auto')
    expect(growing).toHaveLength(1)
    // Every other row is pinned, so Save/Cancel can't be pushed off-screen.
    const saveRow = rows[rows.length - 1]
    expect(saveRow).toHaveTextContent('Save')
    expect(saveRow.style.flexShrink).toBe('0')
  })

  it('makes the textarea flex and scroll instead of resize', () => {
    renderEditor()
    const body = screen.getByRole('textbox', { name: 'Markdown' })
    expect(body.style.flex).toBe('1 1 auto')
    expect(body.style.resize).toBe('none')
  })

  it('scrolls the preview pane internally', async () => {
    const user = userEvent.setup()
    renderEditor()
    await user.click(screen.getByRole('button', { name: /preview/i }))
    const pane = screen.getByTestId('preview').parentElement!
    expect(pane.style.overflowY).toBe('auto')
  })

  it('falls back to natural flow when the viewport is too short', () => {
    const original = window.innerHeight
    Object.defineProperty(window, 'innerHeight', { value: 200, configurable: true })
    try {
      const { container } = renderEditor()
      expect((container.firstChild as HTMLElement).style.height).toBe('')
      const body = screen.getByRole('textbox', { name: 'Markdown' })
      expect(body.style.resize).toBe('vertical')
    } finally {
      Object.defineProperty(window, 'innerHeight', { value: original, configurable: true })
    }
  })

  it('keeps the natural page flow on mobile', () => {
    const original = window.matchMedia
    window.matchMedia = vi.fn(() => ({
      matches: true,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    try {
      const { container } = renderEditor()
      expect((container.firstChild as HTMLElement).style.height).toBe('')
    } finally {
      window.matchMedia = original
    }
  })
})

describe('PageEditor map pages', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    campaignsMock.wikiTitles.mockResolvedValue([])
    campaignsMock.createWikiPage.mockResolvedValue({ id: 'new' })
  })

  it('creates a map page with the map chosen for it', async () => {
    const user = userEvent.setup()
    renderEditor({ page: null, defaultPageType: 'map' })
    expect(screen.getByText('No map chosen')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Choose map' }))
    await user.click(screen.getByRole('button', { name: 'pick-map-stub' }))
    expect(screen.getByText('coast.png')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Replace map' })).toBeInTheDocument()
    // The chosen map is shown above the text being written for it.
    const preview = screen.getByRole('img', { name: 'Map: coast.png' })
    expect(preview).toHaveAttribute('src', '/api/maps/m1/page/1?width=3000')
    expect(
      preview.compareDocumentPosition(screen.getByRole('textbox', { name: 'Markdown' })) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaignsMock.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ page_type: 'map', map_id: 'm1' })
      )
    )
  })

  it("keeps a template's page type", async () => {
    const user = userEvent.setup()
    renderEditor({ page: { title: 'From template', page_type: 'session' } })
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(campaignsMock.createWikiPage).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ page_type: 'session' })
      )
    )
  })

  it('shows no map until one is chosen, and none on an ordinary page', () => {
    const { unmount } = renderEditor({ page: null, defaultPageType: 'map' })
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    unmount()
    renderEditor({ page: existing })
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })

  it("shows an existing map page's map while its text is edited", () => {
    renderEditor({
      page: {
        ...existing,
        page_type: 'map',
        map: { source: 'file', id: 'f1', name: 'sketch.webp', has_thumbnail: true },
      },
    })
    expect(screen.getByRole('img', { name: 'Map: sketch.webp' })).toHaveAttribute(
      'src',
      '/api/campaigns/c1/files/f1'
    )
  })

  it("leaves an existing map page's map and type alone", async () => {
    const user = userEvent.setup()
    campaignsMock.updateWikiPage.mockResolvedValue({ id: 'p1' })
    renderEditor({ page: { ...existing, page_type: 'map' } })
    expect(screen.queryByRole('button', { name: 'Choose map' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campaignsMock.updateWikiPage).toHaveBeenCalled())
    const payload = campaignsMock.updateWikiPage.mock.calls[0][2]
    expect(payload).not.toHaveProperty('page_type')
    expect(payload).not.toHaveProperty('map_id')
  })
})
