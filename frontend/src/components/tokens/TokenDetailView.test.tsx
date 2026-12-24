import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import TokenDetailView from './TokenDetailView'
import realApi from '../../api'
import { itLoadsOnlyTheCurrentItem } from '../../test/detailLoading'

vi.mock('../../api', () => ({
  default: { get: vi.fn(), patch: vi.fn() },
  mediaUrl: (p: string) => `http://localhost${p}`,
}))

let currentTokenId = 't2'
let locationState: Record<string, unknown> | null = null
const navigate = vi.fn()
vi.mock('react-router-dom', () => ({
  useParams: () => ({ tokenId: currentTokenId }),
  useNavigate: () => navigate,
  useLocation: () => ({ pathname: `/tokens/${currentTokenId}`, state: locationState }),
  // A real link in the view; here it reports through the same navigate spy,
  // so the tests still see where it goes and with what state.
  Link: ({
    to,
    state,
    children,
    ...rest
  }: {
    to: string
    state?: unknown
    children?: React.ReactNode
    [key: string]: unknown
  }) => (
    <a
      href={to}
      {...rest}
      onClick={(e) => {
        e.preventDefault()
        navigate(to, state === undefined ? undefined : { state })
      }}
    >
      {children}
    </a>
  ),
}))

let role = 'gm'
vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ user: { role } }),
}))

const toggleFavorite = vi.fn()
vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false, toggleFavorite }),
}))
vi.mock('../maps/InlineTagEditor', () => ({
  default: ({ onSave }: { onSave: (tags: string[]) => void }) => (
    <button onClick={() => onSave(['new'])} data-testid="save-tags">
      save
    </button>
  ),
}))
vi.mock('../TagSection', () => ({
  default: ({
    label,
    canEdit,
    onEdit,
  }: {
    label: string
    canEdit?: boolean
    onEdit: () => void
  }) => (canEdit ? <button onClick={onEdit}>{`edit-${label}`}</button> : <span>{label}</span>),
}))

// The raw transport's generic signatures do not take mock fixtures, so the
// mocks are reached untyped.
const api = realApi as unknown as { get: Mock; patch: Mock }

// Three tokens in the same folder, sorted by filename: t1, t2, t3.
const SIBLINGS = [
  { id: 't1', filename: 'a.png', relative_path: 'DnD/Goblins/a.png' },
  { id: 't2', filename: 'b.png', relative_path: 'DnD/Goblins/b.png' },
  { id: 't3', filename: 'c.png', relative_path: 'DnD/Goblins/c.png' },
]

const detail = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  filename: `${id}.png`,
  relative_path: `DnD/Goblins/${id}.png`,
  file_size: 1024,
  tags: ['goblin'],
  folder_tags: ['green'],
  folder_path: 'Goblins',
  is_explicit: false,
  ...over,
})

// Route api.get by URL: the full token list vs a single token fetch.
const mockApi = (currentId: string, over: Record<string, unknown> = {}) => {
  api.get.mockImplementation((url: string) => {
    // The real endpoint returns {total, tokens}, not a bare array — a fixture
    // that returned the array hid sibling navigation being broken.
    if (url.split('?')[0] === '/tokens')
      return Promise.resolve({ total: SIBLINGS.length, tokens: SIBLINGS })
    return Promise.resolve(detail(currentId, over))
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  currentTokenId = 't2'
  locationState = null
  role = 'gm'
})

describe('TokenDetailView', () => {
  it('shows a spinner before the token loads', () => {
    api.get.mockReturnValue(new Promise(() => {}))
    render(<TokenDetailView />)
    expect(document.querySelector('svg')).toBeInTheDocument()
  })

  it('renders token metadata once loaded', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    await waitFor(() => expect(screen.getByText('t2.png')).toBeInTheDocument())
    expect(screen.getByText('Goblins')).toBeInTheDocument()
  })

  // Issue #361: guests open tokens from a campaign and have no /tokens route.
  it('returns to the referring path when one was passed in navigation state', async () => {
    locationState = { from: '/campaigns/c1/resources' }
    mockApi('t2')
    render(<TokenDetailView />)
    await waitFor(() => expect(screen.getByText('t2.png')).toBeInTheDocument())
    await userEvent.click(screen.getByLabelText('Back to tokens'))
    expect(navigate).toHaveBeenCalledWith('/campaigns/c1/resources', {
      state: { restoreView: true },
    })
  })

  it('falls back to the tokens list when there is no referring path', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    await waitFor(() => expect(screen.getByText('t2.png')).toBeInTheDocument())
    await userEvent.click(screen.getByLabelText('Back to tokens'))
    expect(navigate).toHaveBeenCalledWith('/tokens', { state: { restoreView: true } })
  })

  it('renders the archive placeholder instead of an <img> for an archive token', async () => {
    mockApi('t2', { filename: 'portraits.zip', is_archive: true })
    render(<TokenDetailView />)
    await waitFor(() => expect(screen.getByText(/cannot be previewed/i)).toBeInTheDocument())
    expect(document.querySelector('img')).toBeNull()
  })

  it('plays an animated token and offers no token editor for it', async () => {
    mockApi('t2', { filename: 'flame.webm', is_video: true })
    render(<TokenDetailView />)
    const video = await waitFor(() => {
      const el = document.querySelector('video')
      expect(el).not.toBeNull()
      return el!
    })
    expect(video.getAttribute('src')).toBe('http://localhost/tokens/t2/file')
    expect(video.loop).toBe(true)
    expect(video.muted).toBe(true)
    expect(document.querySelector('img')).toBeNull()
    // A canvas cannot frame a video, so the editor link is not offered.
    expect(document.querySelector('a[href="/tokens/t2/editor"]')).toBeNull()
  })

  it('offers the token editor for a still token', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    await waitFor(() => expect(document.querySelector('img')).not.toBeNull())
    expect(document.querySelector('a[href="/tokens/t2/editor"]')).not.toBeNull()
    expect(document.querySelector('video')).toBeNull()
  })

  it('does not preload an animated neighbour as an image', async () => {
    const created: string[] = []
    // The prefetch hook reaches the global constructor, so stub that.
    vi.stubGlobal(
      'Image',
      class {
        set src(value: string) {
          created.push(value)
        }
      }
    )
    try {
      api.get.mockImplementation((url: string) => {
        if (url.split('?')[0] === '/tokens')
          return Promise.resolve({
            total: 3,
            tokens: [
              SIBLINGS[0],
              SIBLINGS[1],
              { id: 't3', filename: 'c.webm', relative_path: 'DnD/Goblins/c.webm', is_video: true },
            ],
          })
        return Promise.resolve(detail('t2'))
      })
      render(<TokenDetailView />)
      await waitFor(() => expect(created).toContain('http://localhost/tokens/t1/file'))
      expect(created).not.toContain('http://localhost/tokens/t3/file')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('navigates to the next token with the right arrow key', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    await screen.findByText('t2.png')
    // Siblings load via a separate /tokens request; retry the key until the
    // handler sees the loaded list (avoids a race under parallel test load).
    await waitFor(async () => {
      await userEvent.keyboard('{ArrowRight}')
      expect(navigate).toHaveBeenCalledWith('/tokens/t3')
    })
  })

  it('navigates to the previous token with the left arrow key', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    await screen.findByText('t2.png')
    await waitFor(async () => {
      await userEvent.keyboard('{ArrowLeft}')
      expect(navigate).toHaveBeenCalledWith('/tokens/t1')
    })
  })

  it('saves edited token tags', async () => {
    mockApi('t2')
    api.patch.mockResolvedValue({})
    render(<TokenDetailView />)
    await waitFor(() => screen.getByText('edit-Token Tags'))
    await userEvent.click(screen.getByText('edit-Token Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(api.patch).toHaveBeenCalledWith('/tokens/t2', { tags: ['new'] })
  })

  it('saves edited folder tags', async () => {
    mockApi('t2')
    api.patch.mockResolvedValue({})
    render(<TokenDetailView />)
    await waitFor(() => screen.getByText('edit-Folder Tags'))
    await userEvent.click(screen.getByText('edit-Folder Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(api.patch).toHaveBeenCalledWith('/token-folders', { path: 'Goblins', tags: ['new'] })
  })

  it.each(['Token Tags', 'Folder Tags'])('keeps the %s editor open after a save', async (name) => {
    mockApi('t2')
    let saved: (v: object) => void = () => {}
    api.patch.mockReturnValue(new Promise((r) => (saved = r)))
    render(<TokenDetailView />)
    await userEvent.click(await screen.findByText(`edit-${name}`))
    await userEvent.click(screen.getByTestId('save-tags'))
    await act(async () => saved({}))
    expect(screen.getByTestId('save-tags')).toBeInTheDocument()
  })

  it('offers a player no tag editors', async () => {
    role = 'player'
    mockApi('t2')
    render(<TokenDetailView />)
    expect(await screen.findByText('Token Tags')).toBeInTheDocument()
    expect(screen.getByText('Folder Tags')).toBeInTheDocument()
  })

  it('toggles the explicit flag for editors', async () => {
    mockApi('t2')
    api.patch.mockResolvedValue({})
    render(<TokenDetailView />)
    const checkbox = await screen.findByRole('checkbox')
    await userEvent.click(checkbox)
    expect(api.patch).toHaveBeenCalledWith('/tokens/t2', { is_explicit: true })
  })

  it('says so and keeps the tag editor open when saving tags fails', async () => {
    mockApi('t2')
    api.patch.mockRejectedValue(new Error('Tags not saved'))
    render(<TokenDetailView />)
    await userEvent.click(await screen.findByText('edit-Token Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Tags not saved')
    expect(screen.getByTestId('save-tags')).toBeInTheDocument()
  })

  it('says so when saving folder tags fails', async () => {
    mockApi('t2')
    api.patch.mockRejectedValue(new Error('Folder tags not saved'))
    render(<TokenDetailView />)
    await userEvent.click(await screen.findByText('edit-Folder Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Folder tags not saved')
    expect(screen.getByTestId('save-tags')).toBeInTheDocument()
  })

  it('leaves the explicit flag off and says so when saving it fails', async () => {
    mockApi('t2')
    api.patch.mockRejectedValue(new Error('Flag not saved'))
    render(<TokenDetailView />)
    const checkbox = await screen.findByRole('checkbox')
    await userEvent.click(checkbox)
    expect(await screen.findByRole('alert')).toHaveTextContent('Flag not saved')
    expect(screen.getByRole('checkbox')).not.toBeChecked()
  })

  it('favourites the token from the overflow menu', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    // Favourite lives in the overflow menu with campaigns and share links.
    await userEvent.click(await screen.findByRole('button', { name: 'More actions' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Add to favorites' }))
    expect(toggleFavorite).toHaveBeenCalledWith('token', 't2')
  })

  it('shows the position of the token within its folder', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    expect(await screen.findByText('2 / 3')).toBeInTheDocument()
  })

  // The arrows are new: arrow keys and swipe already worked, but there was no
  // visible control for navigating with a mouse.
  it('steps between tokens with the arrow buttons', async () => {
    mockApi('t2')
    render(<TokenDetailView />)
    await userEvent.click(await screen.findByRole('button', { name: /^Next token/ }))
    expect(navigate).toHaveBeenCalledWith('/tokens/t3')
    await userEvent.click(screen.getByRole('button', { name: /^Previous token/ }))
    expect(navigate).toHaveBeenCalledWith('/tokens/t1')
  })
})

describe('TokenDetailView loading', () => {
  itLoadsOnlyTheCurrentItem({
    base: '/tokens',
    item: (id, name) => detail(id, { filename: name }),
    get: api.get,
    mount: (id) => {
      currentTokenId = id
      const { rerender } = render(<TokenDetailView />)
      return (next) => {
        currentTokenId = next
        rerender(<TokenDetailView />)
      }
    },
  })
})
