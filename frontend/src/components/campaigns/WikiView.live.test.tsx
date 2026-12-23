import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import WikiView from './WikiView'
import { campaigns, type Schema } from '../../api'
import { CLIENT_ID } from '../../api/clientId'
import { installLive, sayHello, tell, uninstallLive } from '../../test/fakeLive'

vi.mock('../../api', () => ({
  client: { get: vi.fn(() => Promise.resolve({})) },
  mediaUrl: (path: string) => path,
  campaigns: {
    listWikiPages: vi.fn(),
    getWikiPage: vi.fn(),
    updateWikiPage: vi.fn(),
    wikiTitles: vi.fn(() => Promise.resolve([])),
    listResources: vi.fn(() => Promise.resolve([])),
    fileUrl: () => '/file',
  },
}))
vi.mock('../../hooks/useKeepAwake', () => ({ default: () => {} }))
vi.mock('../../context/AudioPlayerContext', () => ({
  useAudioPlayer: () => ({ playQueue: vi.fn(), isCurrent: () => false, isPlayingId: () => false }),
}))
const api = campaigns as unknown as Record<keyof typeof campaigns, Mock>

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
  visibility: 'group',
  parent_id: null,
  icon: null,
  can_edit: true,
  is_mine: true,
  can_classify: true,
  can_delete: true,
  is_hidden: false,
  body: 'Here be dragons',
  backlinks: [],
}
const changed = { type: 'note.updated', id: 'p1', campaign_id: 'c1' } as const
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 400)))

async function open() {
  render(
    <MemoryRouter>
      <WikiView campaign={campaign} isOwner />
    </MemoryRouter>
  )
  await screen.findByText('Here be dragons')
  sayHello()
  api.getWikiPage.mockClear()
  api.listWikiPages.mockClear()
}
const edit = async () => {
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  return (await screen.findByLabelText('Markdown')) as HTMLTextAreaElement
}

beforeEach(() => {
  vi.clearAllMocks()
  api.listWikiPages.mockResolvedValue([page])
  api.getWikiPage.mockResolvedValue(page)
  api.updateWikiPage.mockResolvedValue({ id: 'p1', updated_at: 't2' })
  installLive()
})
afterEach(uninstallLive)

describe('a note changed somewhere else', () => {
  it('shows its new text to somebody reading it', async () => {
    await open()
    api.getWikiPage.mockResolvedValue({ ...page, body: 'The dragons left' })
    tell(changed)
    expect(await screen.findByText('The dragons left')).toBeInTheDocument()
  })

  it('is followed in the page list', async () => {
    await open()
    api.listWikiPages.mockResolvedValue([page, { ...page, id: 'p2', title: 'Harbour' }])
    tell({ ...changed, id: 'p2' })
    expect(await screen.findByText('Harbour')).toBeInTheDocument()
    expect(screen.getByText('Here be dragons')).toBeInTheDocument()
  })

  // 403 is the server's answer for a note no longer shared with this reader.
  it.each([404, 403])('closes when it was deleted or taken back (%i)', async (status) => {
    await open()
    api.getWikiPage.mockRejectedValue(Object.assign(new Error('gone'), { status }))
    api.listWikiPages.mockResolvedValue([])
    tell({ ...changed, type: 'note.deleted' })
    await waitFor(() => expect(screen.queryByText('Here be dragons')).toBeNull())
  })

  it('stays on screen when it could not be fetched', async () => {
    await open()
    api.getWikiPage.mockRejectedValue(new Error('offline'))
    tell(changed)
    await waitFor(() => expect(api.getWikiPage).toHaveBeenCalled())
    await settle()
    expect(screen.getByText('Here be dragons')).toBeInTheDocument()
  })

  it('is not fetched again for a change made here', async () => {
    await open()
    tell({ ...changed, origin: CLIENT_ID }, { ...changed, campaign_id: 'other' })
    await settle()
    expect(api.getWikiPage).not.toHaveBeenCalled()
  })

  it('tells somebody editing it, and leaves their draft alone', async () => {
    await open()
    const body = await edit()
    fireEvent.change(body, { target: { value: 'Here be wyverns' } })
    api.getWikiPage.mockResolvedValue({ ...page, body: 'The dragons left' })
    tell(changed)
    expect(await screen.findByText(/changed somewhere else/)).toBeInTheDocument()
    expect(body).toHaveValue('Here be wyverns')

    // Given up, the page is as the other person left it.
    vi.stubGlobal('confirm', () => true)
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByText('The dragons left')).toBeInTheDocument()
    vi.unstubAllGlobals()
  })

  it('says nothing to somebody editing it when the text is the same', async () => {
    await open()
    await edit()
    api.getWikiPage.mockResolvedValue({ ...page, updated_at: 'later', is_hidden: true })
    tell(changed)
    await waitFor(() => expect(api.getWikiPage).toHaveBeenCalled())
    await settle()
    expect(screen.queryByText(/changed somewhere else/)).toBeNull()
  })

  it('takes a page read before the last save here for no change by others', async () => {
    api.getWikiPage.mockResolvedValue({ ...page, updated_at: '2026-01-01T10:00:05' })
    await open()
    await edit()
    const stale = { ...page, body: 'As it was before', updated_at: '2026-01-01T10:00:04' }
    api.getWikiPage.mockResolvedValue(stale)
    tell(changed)
    await waitFor(() => expect(api.getWikiPage).toHaveBeenCalled())
    await settle()
    expect(screen.queryByText(/changed somewhere else/)).toBeNull()

    api.getWikiPage.mockResolvedValue({ ...stale, updated_at: '2026-01-01T10:00:06' })
    tell(changed)
    expect(await screen.findByText(/changed somewhere else/)).toBeInTheDocument()
  })

  it('leaves the editor open when the page was deleted under it', async () => {
    await open()
    const body = await edit()
    fireEvent.change(body, { target: { value: 'Unsaved thoughts' } })
    api.getWikiPage.mockRejectedValue(Object.assign(new Error('gone'), { status: 404 }))
    tell({ ...changed, type: 'note.deleted' })
    await waitFor(() => expect(api.getWikiPage).toHaveBeenCalled())
    await settle()
    expect(screen.getByLabelText('Markdown')).toHaveValue('Unsaved thoughts')
  })
})
