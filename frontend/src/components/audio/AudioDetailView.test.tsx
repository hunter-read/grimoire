import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import AudioDetailView from './AudioDetailView'
import api, { imageSources } from '../../api'
import { itLoadsOnlyTheCurrentItem } from '../../test/detailLoading'

vi.mock('../../api', () => ({
  default: { get: vi.fn(), patch: vi.fn() },
  mediaUrl: (p: string) => `http://localhost${p}`,
  imageSources: {
    uploadAudioCover: vi.fn(),
    setAudioCover: vi.fn(),
    deleteAudioCover: vi.fn(),
    search: vi.fn(() =>
      Promise.resolve([
        { resource_type: 'map', resource_id: 'm1', name: 'ruins.png', has_thumbnail: true },
      ])
    ),
    thumbUrl: (type: string, id: string) => `/api/${type}s/${id}/thumbnail`,
  },
}))

let locationState: { from: string } | null = null
const navigate = vi.fn()
let currentAudioId = 'a1'
vi.mock('react-router-dom', () => ({
  useParams: () => ({ audioId: currentAudioId }),
  useNavigate: () => navigate,
  useLocation: () => ({ pathname: `/audio/${currentAudioId}`, state: locationState }),
}))

// AudioPlayer is a context controller; stub it to a button so we don't need the provider.
vi.mock('./AudioPlayer', () => ({
  default: () => <button>play</button>,
}))
const toggleFavorite = vi.fn()
vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false, toggleFavorite }),
}))
// Cover art is a gm/admin affordance (issue #286); default to an admin so it renders.
let authUser: { id: string; role: string } = { id: 'u1', role: 'admin' }
vi.mock('../../context/AuthContext', () => ({
  useAuth: () => (authUser ? { user: authUser } : null),
}))
// Stub the tag editor to immediately save, so the save-tag handlers run.
vi.mock('../maps/InlineTagEditor', () => ({
  default: ({ onSave }: { onSave: (tags: string[]) => void }) => (
    <button onClick={() => onSave(['new'])} data-testid="save-tags">
      save
    </button>
  ),
}))
// TagSection exposes an Edit button via onEdit.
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

beforeEach(() => {
  vi.clearAllMocks()
  authUser = { id: 'u1', role: 'admin' }
  locationState = null
})

const detail = (over = {}) => ({
  id: 'a1',
  filename: 'tavern.mp3',
  title: 'Tavern Night',
  artist: 'Bardcore',
  album: 'Inn',
  duration: 125,
  file_size: 2048,
  has_artwork: true,
  relative_path: 'audio/Ambient/tavern.mp3',
  tags: ['ambient'],
  folder_tags: ['cozy'],
  folder_path: 'Ambient',
  ...over,
})

describe('AudioDetailView', () => {
  it('shows a spinner before the track loads', () => {
    vi.mocked(api.get).mockReturnValue(new Promise(() => {}))
    render(<AudioDetailView />)
    expect(document.querySelector('svg')).toBeInTheDocument()
  })

  // Issue #361: guests open tracks from a campaign and have no /audio route.
  it('returns to the referring path when one was passed in navigation state', async () => {
    locationState = { from: '/campaigns/c1/resources' }
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    await waitFor(() => expect(screen.getByText('Bardcore')).toBeInTheDocument())
    await userEvent.click(screen.getByLabelText('Back to audio'))
    expect(navigate).toHaveBeenCalledWith('/campaigns/c1/resources', {
      state: { restoreView: true },
    })
  })

  it('falls back to the audio list when there is no referring path', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    await waitFor(() => expect(screen.getByText('Bardcore')).toBeInTheDocument())
    await userEvent.click(screen.getByLabelText('Back to audio'))
    expect(navigate).toHaveBeenCalledWith('/audio', { state: { restoreView: true } })
  })

  it('renders track metadata once loaded', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    await waitFor(() => expect(screen.getByText('Bardcore')).toBeInTheDocument())
    expect(screen.getByText('Inn')).toBeInTheDocument()
    // duration 125s -> 2:05
    expect(screen.getByText('2:05')).toBeInTheDocument()
    // play control (stubbed)
    expect(screen.getByRole('button', { name: /play/i })).toBeInTheDocument()
  })

  it('renders the music placeholder when no artwork', async () => {
    vi.mocked(api.get).mockResolvedValue(detail({ has_artwork: false }))
    const { container } = render(<AudioDetailView />)
    // Title appears in the toolbar and the metadata row.
    await waitFor(() => expect(screen.getAllByText('Tavern Night').length).toBeGreaterThan(0))
    // No artwork image rendered.
    expect(container.querySelector('img')).toBeNull()
  })

  it('renders the archive placeholder (no player) for an audio archive', async () => {
    vi.mocked(api.get).mockResolvedValue(
      detail({
        filename: 'ambience.zip',
        title: '',
        artist: '',
        album: '',
        duration: 0,
        has_artwork: false,
        is_archive: true,
      })
    )
    render(<AudioDetailView />)
    await waitFor(() => expect(screen.getByText(/cannot be previewed/i)).toBeInTheDocument())
    expect(screen.queryByRole('button', { name: /play/i })).toBeNull()
  })

  it('saves edited track tags', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    vi.mocked(api.patch).mockResolvedValue({})
    render(<AudioDetailView />)
    await waitFor(() => screen.getByText('edit-Track Tags'))
    await userEvent.click(screen.getByText('edit-Track Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(api.patch).toHaveBeenCalledWith('/audio/a1', { tags: ['new'] })
  })

  it('saves edited folder tags', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    vi.mocked(api.patch).mockResolvedValue({})
    render(<AudioDetailView />)
    await waitFor(() => screen.getByText('edit-Folder Tags'))
    await userEvent.click(screen.getByText('edit-Folder Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(api.patch).toHaveBeenCalledWith('/audio-folders', { path: 'Ambient', tags: ['new'] })
  })

  it.each(['Track Tags', 'Folder Tags'])('keeps the %s editor open after a save', async (name) => {
    vi.mocked(api.get).mockResolvedValue(detail())
    let saved: (v: object) => void = () => {}
    vi.mocked(api.patch).mockReturnValue(new Promise((r) => (saved = r)) as never)
    render(<AudioDetailView />)
    await userEvent.click(await screen.findByText(`edit-${name}`))
    await userEvent.click(screen.getByTestId('save-tags'))
    await act(async () => saved({}))
    expect(screen.getByTestId('save-tags')).toBeInTheDocument()
  })

  it('offers a player no tag editors', async () => {
    authUser = { id: 'u2', role: 'player' }
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    expect(await screen.findByText('Track Tags')).toBeInTheDocument()
    expect(screen.getByText('Folder Tags')).toBeInTheDocument()
  })

  it('keeps the tag editor open and shows the error when saving folder tags fails', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    vi.mocked(api.patch).mockRejectedValue(new Error('tag save failed'))
    render(<AudioDetailView />)
    await userEvent.click(await screen.findByText('edit-Folder Tags'))
    await userEvent.click(screen.getByTestId('save-tags'))
    expect(await screen.findByRole('alert')).toHaveTextContent('tag save failed')
    expect(screen.getByTestId('save-tags')).toBeInTheDocument()
  })

  describe('cover art (issue #286)', () => {
    it('hides the cover control from players', async () => {
      authUser = { id: 'u2', role: 'player' }
      vi.mocked(api.get).mockResolvedValue(detail())
      render(<AudioDetailView />)
      await waitFor(() => expect(api.get).toHaveBeenCalled())
      await waitFor(() => expect(screen.getAllByText('Tavern Night').length).toBeGreaterThan(0))
      expect(screen.queryByRole('button', { name: /Change cover/i })).not.toBeInTheDocument()
    })

    it('offers "set cover" when the track has no artwork at all', async () => {
      vi.mocked(api.get).mockResolvedValue(detail({ has_artwork: false }))
      render(<AudioDetailView />)
      await waitFor(() => screen.getByRole('button', { name: /Set cover/i }))
    })

    it('uploads a cover and refreshes the track', async () => {
      vi.mocked(api.get).mockResolvedValue(detail())
      vi.mocked(imageSources.uploadAudioCover).mockResolvedValue({ cover_image: 'a1.png' })
      render(<AudioDetailView />)
      await waitFor(() => screen.getByRole('button', { name: /Change cover/i }))

      await userEvent.click(screen.getByRole('button', { name: /Change cover/i }))
      const file = new File(['x'], 'c.png', { type: 'image/png' })
      await userEvent.upload(screen.getByTestId('image-picker-input'), file)
      await userEvent.click(screen.getByRole('button', { name: /Set image/i }))

      await waitFor(() => expect(imageSources.uploadAudioCover).toHaveBeenCalledWith('a1', file))
      // The track is re-fetched so has_cover/has_artwork reflect the new state.
      // Counted by endpoint rather than in total: the view also lists the folder's
      // tracks for prev/next navigation, which is not what this asserts.
      const trackFetches = vi.mocked(api.get).mock.calls.filter((c) => c[0] === '/audio/a1')
      expect(trackFetches).toHaveLength(2)
    })

    it('sets the cover from a library image', async () => {
      vi.mocked(api.get).mockResolvedValue(detail())
      vi.mocked(imageSources.setAudioCover).mockResolvedValue({ cover_image: 'a1.webp' })
      render(<AudioDetailView />)
      await waitFor(() => screen.getByRole('button', { name: /Change cover/i }))

      await userEvent.click(screen.getByRole('button', { name: /Change cover/i }))
      await userEvent.click(screen.getByRole('button', { name: /Browse library/i }))
      await waitFor(() => expect(screen.getByText('ruins.png')).toBeInTheDocument())
      await userEvent.click(screen.getByText('ruins.png'))
      await userEvent.click(screen.getByRole('button', { name: /Set image/i }))

      await waitFor(() =>
        expect(imageSources.setAudioCover).toHaveBeenCalledWith('a1', 'map', 'm1')
      )
    })

    it('removes a set cover, but only offers it when one is set', async () => {
      vi.mocked(api.get).mockResolvedValue(detail({ has_cover: true }))
      vi.mocked(imageSources.deleteAudioCover).mockResolvedValue({ status: 'ok' })
      render(<AudioDetailView />)
      await waitFor(() => screen.getByRole('button', { name: /Change cover/i }))

      await userEvent.click(screen.getByRole('button', { name: /Change cover/i }))
      await userEvent.click(screen.getByRole('button', { name: /^Remove$/i }))

      await waitFor(() => expect(imageSources.deleteAudioCover).toHaveBeenCalledWith('a1'))
    })

    it('does not offer removal for folder or embedded art', async () => {
      // has_artwork without has_cover means the art comes from the library or
      // the file's own tags — neither is Grimoire's to delete.
      vi.mocked(api.get).mockResolvedValue(detail({ has_artwork: true, has_cover: false }))
      render(<AudioDetailView />)
      await waitFor(() => screen.getByRole('button', { name: /Change cover/i }))

      await userEvent.click(screen.getByRole('button', { name: /Change cover/i }))
      expect(screen.queryByRole('button', { name: /^Remove$/i })).not.toBeInTheDocument()
    })
  })

  it('favourites the track from the overflow menu', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    // Favourite lives in the overflow menu with campaigns and share links.
    await userEvent.click(await screen.findByRole('button', { name: 'More actions' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Add to favorites' }))
    expect(toggleFavorite).toHaveBeenCalledWith('audio', 'a1')
  })

  describe('sibling navigation', () => {
    const SIBLINGS = [
      { id: 'a0', filename: 'a.mp3', relative_path: 'audio/Ambient/a.mp3' },
      { id: 'a1', filename: 'tavern.mp3', relative_path: 'audio/Ambient/tavern.mp3' },
      { id: 'a2', filename: 'z.mp3', relative_path: 'audio/Ambient/z.mp3' },
    ]

    // Route by URL: the folder list vs the track itself.
    const mockApi = (over = {}) => {
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url.split('?')[0] === '/audio')
          return Promise.resolve({ total: SIBLINGS.length, audio: SIBLINGS })
        return Promise.resolve(detail(over))
      })
    }

    it('shows the position of the track within its folder', async () => {
      mockApi()
      render(<AudioDetailView />)
      expect(await screen.findByText('2 / 3')).toBeInTheDocument()
    })

    it('steps to the next track with the arrow button', async () => {
      mockApi()
      render(<AudioDetailView />)
      await userEvent.click(await screen.findByRole('button', { name: 'Next track' }))
      expect(navigate).toHaveBeenCalledWith('/audio/a2')
    })

    it('steps to the previous track with the arrow button', async () => {
      mockApi()
      render(<AudioDetailView />)
      await userEvent.click(await screen.findByRole('button', { name: 'Previous track' }))
      expect(navigate).toHaveBeenCalledWith('/audio/a0')
    })

    it('steps with the arrow keys', async () => {
      mockApi()
      render(<AudioDetailView />)
      await screen.findByText('2 / 3')
      await userEvent.keyboard('{ArrowRight}')
      expect(navigate).toHaveBeenCalledWith('/audio/a2')
      await userEvent.keyboard('{ArrowLeft}')
      expect(navigate).toHaveBeenCalledWith('/audio/a0')
    })

    it('offers no navigation for an archive, which has no player pane', async () => {
      mockApi({ filename: 'pack.zip', is_archive: true })
      render(<AudioDetailView />)
      await waitFor(() => expect(screen.getByText(/cannot be previewed/i)).toBeInTheDocument())
      expect(screen.queryByRole('button', { name: 'Next track' })).not.toBeInTheDocument()
    })
  })
})

describe('AudioDetailView — screen readers', () => {
  it('names the page with an h1 and the tab title', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Tavern Night' })
    ).toBeInTheDocument()
    // The title is set by an effect, which can land after the heading renders.
    await waitFor(() => expect(document.title).toBe('Tavern Night - Grimoire'))
    expect(screen.getByRole('heading', { level: 2, name: 'Track Details' })).toBeInTheDocument()
  })

  it('reads the duration in words rather than as a clock', async () => {
    vi.mocked(api.get).mockResolvedValue(detail())
    render(<AudioDetailView />)
    expect(await screen.findByText('2 minutes, 5 seconds')).toHaveClass('sr-only')
    expect(screen.getByText('2:05')).toHaveAttribute('aria-hidden', 'true')
  })
})

describe('AudioDetailView loading', () => {
  beforeEach(() => {
    currentAudioId = 'a1'
  })

  itLoadsOnlyTheCurrentItem({
    base: '/audio',
    item: (id, name) => detail({ id, title: name }),
    get: vi.mocked(api.get),
    mount: (id) => {
      currentAudioId = id
      const { rerender } = render(<AudioDetailView />)
      return (next) => {
        currentAudioId = next
        rerender(<AudioDetailView />)
      }
    },
  })
})
