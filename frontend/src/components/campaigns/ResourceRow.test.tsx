import type { ComponentProps } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import ResourceRow from './ResourceRow'

vi.mock('../../api', () => ({
  campaigns: {
    fileUrl: (cid: string, id: string) => `http://localhost/campaigns/${cid}/files/${id}`,
  },
  mediaUrl: (p: string, q?: Record<string, string>) =>
    `http://localhost${p}${q ? `?${new URLSearchParams(q)}` : ''}`,
}))
vi.mock('../audio/AudioPlayer', () => ({
  default: ({ track }: ComponentProps<typeof import('../audio/AudioPlayer').default>) => (
    <span data-testid="audio-player">{track?.id}</span>
  ),
}))

let currentId: string | null = null
let playingId: string | null = null
vi.mock('../../context/AudioPlayerContext', () => ({
  useAudioPlayer: () => ({
    isCurrent: (id: string) => id === currentId,
    isPlayingId: (id: string) => id === playingId,
  }),
}))

beforeEach(() => {
  vi.clearAllMocks()
  currentId = null
  playingId = null
})

const resource = (over = {}) => ({
  id: 'r1',
  resource_type: 'audio',
  resource_id: 'a1',
  name: 'Tavern Night',
  has_thumbnail: true,
  is_image: false,
  visibility: 'public',
  category_id: null,
  ...over,
})

const baseProps = (over = {}) => ({
  campaignId: 'c1',
  isOwner: false,
  isGmCampaign: false,
  members: [],
  categories: [],
  onRemove: vi.fn(),
  onSetVisibility: vi.fn(),
  onSetShares: vi.fn(),
  onSetCategory: vi.fn(),
  onDragStart: vi.fn(),
  ...over,
})

function renderRow(resourceOver = {}, propsOver = {}) {
  return render(
    <MemoryRouter>
      <ResourceRow resource={resource(resourceOver)} {...baseProps(propsOver)} />
    </MemoryRouter>
  )
}

describe('ResourceRow — audio', () => {
  it('renders an audio player and uses the artwork endpoint for the thumbnail', () => {
    const { container } = renderRow()
    expect(screen.getByTestId('audio-player')).toHaveTextContent('a1')
    const img = container.querySelector('img')
    expect(img?.getAttribute('src')).toContain('/audio/a1/artwork?size=thumb')
  })

  // Title is now a real <Link> — middle/ctrl-click opens in a new tab natively.
  it('renders the title as a link to the audio detail page', () => {
    renderRow()
    const link = screen.getByRole('link', { name: /open tavern night/i })
    expect(link.getAttribute('href')).toBe('/audio/a1')
  })
})

describe('ResourceRow — other types', () => {
  // File resources render a plain <a href target="_blank"> — opens in a new tab
  // natively on any click (primary or modified).
  it('renders a file resource title as an anchor opening in a new tab', () => {
    renderRow({ resource_type: 'file', resource_id: 'f1', name: 'handout.pdf' })
    const link = screen.getByRole('link', { name: /open handout\.pdf/i })
    expect(link.getAttribute('href')).toContain('/campaigns/c1/files/f1')
    expect(link.getAttribute('target')).toBe('_blank')
  })

  it('owner sees a remove control', async () => {
    const onRemove = vi.fn()
    renderRow(
      { resource_type: 'map', resource_id: 'm1', name: 'Cave' },
      { isOwner: true, onRemove }
    )
    await userEvent.click(screen.getByRole('button', { name: /remove cave/i }))
    expect(onRemove).toHaveBeenCalled()
  })

  it('owner in a GM campaign can change visibility and category', async () => {
    const onSetVisibility = vi.fn()
    const onSetCategory = vi.fn()
    renderRow(
      { resource_type: 'map', resource_id: 'm1', name: 'Cave' },
      {
        isOwner: true,
        isGmCampaign: true,
        categories: [{ id: 'c1', name: 'Handouts' }],
        onSetVisibility,
        onSetCategory,
      }
    )
    const selects = screen.getAllByRole('combobox')
    await userEvent.selectOptions(selects[0], 'private')
    expect(onSetVisibility).toHaveBeenCalledWith('r1', 'private')
    await userEvent.selectOptions(selects[1], 'c1')
    expect(onSetCategory).toHaveBeenCalledWith('r1', 'c1')
  })

  it('renders private-share checkboxes for a private resource in a GM campaign', async () => {
    const onSetShares = vi.fn()
    renderRow(
      {
        resource_type: 'map',
        resource_id: 'm1',
        name: 'Cave',
        visibility: 'private',
        shared_user_ids: [],
      },
      {
        isOwner: true,
        isGmCampaign: true,
        members: [{ user_id: 'u2', username: 'bob' }],
        onSetShares,
      }
    )
    const checkbox = screen.getByRole('checkbox')
    await userEvent.click(checkbox)
    expect(onSetShares).toHaveBeenCalledWith('r1', ['u2'])
  })

  it('non-owner in a GM campaign sees the visibility label', () => {
    renderRow(
      { resource_type: 'map', resource_id: 'm1', name: 'Cave' },
      { isOwner: false, isGmCampaign: true }
    )
    // The visibility text label is shown instead of editor controls.
    expect(screen.getByText(/public/i)).toBeInTheDocument()
  })
})

describe('ResourceRow — now playing', () => {
  // The row's title is a real <Link>, so it needs a router context.
  const renderRow = (over: object = {}) =>
    render(
      <MemoryRouter>
        <ResourceRow {...baseProps()} resource={resource(over)} />
      </MemoryRouter>
    )

  it('shows an animated indicator for the playing resource', () => {
    currentId = 'a1'
    playingId = 'a1'
    renderRow()
    expect(screen.getByRole('img', { name: 'Now playing' })).toBeInTheDocument()
  })

  it('reports a current-but-paused resource as paused', () => {
    currentId = 'a1'
    playingId = null
    renderRow()
    expect(screen.getByRole('img', { name: 'Current track, paused' })).toBeInTheDocument()
  })

  it('shows no indicator for a resource that is not the current track', () => {
    currentId = 'other'
    playingId = 'other'
    renderRow()
    expect(screen.queryByRole('img', { name: /now playing|paused/i })).not.toBeInTheDocument()
  })

  it('does not mark a non-audio resource sharing the current track id', () => {
    currentId = 'a1'
    playingId = 'a1'
    render(
      <MemoryRouter>
        <ResourceRow {...baseProps()} resource={resource({ resource_type: 'book' })} />
      </MemoryRouter>
    )
    expect(screen.queryByRole('img', { name: /now playing|paused/i })).not.toBeInTheDocument()
  })
})

describe('ResourceRow — downloading a file', () => {
  it('offers every viewer a download of an uploaded file, keeping its name', () => {
    renderRow({
      resource_type: 'file',
      resource_id: 'f1',
      name: 'strahd-token.png',
      is_image: true,
    })

    const link = screen.getByRole('link', { name: 'Download strahd-token.png' })
    expect(link).toHaveAttribute('href', 'http://localhost/campaigns/c1/files/f1')
    // Empty, so the browser keeps the filename the server sends.
    expect(link).toHaveAttribute('download', '')
  })

  it('also offers it to the owner, beside the opening link', () => {
    renderRow({ resource_type: 'file', resource_id: 'f1', name: 'handout.pdf' }, { isOwner: true })

    expect(screen.getByRole('link', { name: 'Download handout.pdf' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /handout\.pdf.*new tab/ })).toHaveAttribute(
      'target',
      '_blank'
    )
  })

  it('offers no download for library resources, which open in the app', () => {
    renderRow({ resource_type: 'map', resource_id: 'm1', name: 'Barovia' })
    expect(screen.queryByRole('link', { name: /^Download/ })).not.toBeInTheDocument()
  })
})

describe('ResourceRow — reopening a token', () => {
  const token = {
    resource_type: 'file',
    resource_id: 'f1',
    name: 'strahd-token.png',
    is_image: true,
  }

  it('lets the GM reopen a token that kept its recipe', () => {
    renderRow({ ...token, token_editable: true }, { isOwner: true })
    const edit = screen.getByRole('link', { name: 'Edit strahd-token.png in the token editor' })
    expect(edit).toHaveAttribute('href', '/tokens/editor')
  })

  it('opens the editor bound to update this file', async () => {
    function EditorProbe() {
      return <pre data-testid="editor-state">{JSON.stringify(useLocation().state)}</pre>
    }
    render(
      <MemoryRouter>
        <Routes>
          <Route
            path="/"
            element={
              <ResourceRow
                resource={resource({ ...token, token_editable: true })}
                {...baseProps({ isOwner: true })}
              />
            }
          />
          <Route path="/tokens/editor" element={<EditorProbe />} />
        </Routes>
      </MemoryRouter>
    )
    await userEvent.click(screen.getByRole('link', { name: /token editor/ }))
    expect(JSON.parse((await screen.findByTestId('editor-state')).textContent || '')).toEqual({
      campaignId: 'c1',
      fileId: 'f1',
      memberName: 'strahd-token.png',
      saveAs: 'file',
      recipe: { kind: 'file', targetId: 'f1' },
    })
  })

  it('offers nothing to reopen for a plain image', () => {
    renderRow({ ...token, token_editable: false }, { isOwner: true })
    expect(screen.queryByRole('link', { name: /token editor/ })).not.toBeInTheDocument()
  })

  it('keeps it from players, who cannot change the file', () => {
    renderRow({ ...token, token_editable: true }, { isOwner: false })
    expect(screen.queryByRole('link', { name: /token editor/ })).not.toBeInTheDocument()
  })
})
