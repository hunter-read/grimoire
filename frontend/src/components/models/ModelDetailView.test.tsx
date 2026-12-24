import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  MemoryRouter,
  Routes,
  Route,
  useLocation,
  createMemoryRouter,
  RouterProvider,
} from 'react-router-dom'
import ModelDetailView from './ModelDetailView'
import api from '../../api'
import { itLoadsOnlyTheCurrentItem } from '../../test/detailLoading'

vi.mock('../../api', () => ({
  default: { get: vi.fn(), patch: vi.fn(() => Promise.resolve({})) },
  mediaUrl: (p: string) => `http://localhost${p}`,
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
}))

// The viewer is covered by its own suite; stub it so this file tests the page.
vi.mock('./ModelViewerPane', () => ({
  default: ({ model }: { model: { filename: string } }) => (
    <div data-testid="viewer">{model.filename}</div>
  ),
}))

const toggleFavorite = vi.fn()
vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false, toggleFavorite }),
}))
vi.mock('../DownloadVersionButton', () => ({ default: () => null }))
vi.mock('../VariantPicker', () => ({ default: () => null }))
vi.mock('../maps/InlineTagEditor', () => ({
  default: ({ onSave }: { onSave: (tags: string[]) => void }) => (
    <div data-testid="tag-editor">
      <button onClick={() => onSave(['orc'])}>save-tags</button>
    </div>
  ),
}))

const navigate = vi.fn()
vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return { ...actual, useNavigate: () => navigate }
})

let isMobile = false
vi.mock('../../hooks/useIsMobile', () => ({ default: () => isMobile }))

let role = 'admin'
vi.mock('../../context/AuthContext', () => ({ useAuth: () => ({ user: { id: 'u1', role } }) }))

const aModel = (over: Record<string, unknown> = {}) => ({
  id: 'm1',
  filename: 'goblin-archer.stl',
  relative_path: 'models/Goblins/goblin-archer.stl',
  folder_path: 'Goblins',
  folder_tags: [],
  tags: ['goblin'],
  file_size: 5 * 1048576,
  triangle_count: 12480,
  is_supported: true,
  is_explicit: false,
  is_missing: false,
  is_archive: false,
  viewer_loader: 'stl',
  viewer_available: true,
  variants: [],
  ...over,
})

// Where the back link landed, and with what state.
function GalleryProbe() {
  const { pathname, state } = useLocation()
  return <div data-testid="gallery">{`${pathname}|${JSON.stringify(state)}`}</div>
}

function renderAt(model: ReturnType<typeof aModel>) {
  vi.mocked(api.get).mockResolvedValue(model)
  return render(
    <MemoryRouter initialEntries={['/models/m1']}>
      <Routes>
        <Route path="/models/:modelId" element={<ModelDetailView />} />
        <Route path="/models" element={<GalleryProbe />} />
      </Routes>
    </MemoryRouter>
  )
}

describe('ModelDetailView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    role = 'admin'
    isMobile = false
  })

  it('renders the filename and the viewer', async () => {
    renderAt(aModel())
    expect(await screen.findByTestId('viewer')).toHaveTextContent('goblin-archer.stl')
  })

  it('shows the triangle count formatted', async () => {
    renderAt(aModel())
    expect(await screen.findByText('12,480')).toBeInTheDocument()
  })

  it('hides the triangle count when unknown', async () => {
    // 0 means "not a binary STL", not "an empty mesh" — showing it would read
    // as a real measurement.
    renderAt(aModel({ triangle_count: 0 }))
    await screen.findByTestId('viewer')
    expect(screen.queryByText('Triangles')).not.toBeInTheDocument()
  })

  it('shows the support state', async () => {
    renderAt(aModel())
    expect(await screen.findByText('Presupported')).toBeInTheDocument()
  })

  it('shows unknown support state', async () => {
    renderAt(aModel({ is_supported: null }))
    expect(await screen.findByText('Unknown')).toBeInTheDocument()
  })

  it('cycles the support state unknown → presupported', async () => {
    renderAt(aModel({ is_supported: null }))
    await userEvent.click(await screen.findByText('Unknown'))
    await waitFor(() =>
      expect(api.patch).toHaveBeenCalledWith('/models/m1', { is_supported: true })
    )
  })

  it('cycles presupported → unsupported', async () => {
    renderAt(aModel({ is_supported: true }))
    await userEvent.click(await screen.findByText('Presupported'))
    await waitFor(() =>
      expect(api.patch).toHaveBeenCalledWith('/models/m1', { is_supported: false })
    )
  })

  it('cycles unsupported back to unknown', async () => {
    renderAt(aModel({ is_supported: false }))
    await userEvent.click(await screen.findByText('Unsupported'))
    await waitFor(() =>
      expect(api.patch).toHaveBeenCalledWith('/models/m1', { is_supported: null })
    )
  })

  it('does not offer the support toggle to a player', async () => {
    role = 'player'
    renderAt(aModel())
    await screen.findByTestId('viewer')
    expect(screen.getByText('Presupported').tagName).not.toBe('BUTTON')
  })

  it('renders model tags', async () => {
    renderAt(aModel())
    expect(await screen.findByText('goblin')).toBeInTheDocument()
  })

  it('shows the archive placeholder instead of a viewer for an archive', async () => {
    renderAt(aModel({ is_archive: true, filename: 'pack.zip' }))
    await waitFor(() => expect(screen.queryByTestId('viewer')).not.toBeInTheDocument())
  })

  it('shows a spinner until the model loads', () => {
    vi.mocked(api.get).mockReturnValue(new Promise(() => {}))
    render(
      <MemoryRouter initialEntries={['/models/m1']}>
        <Routes>
          <Route path="/models/:modelId" element={<ModelDetailView />} />
        </Routes>
      </MemoryRouter>
    )
    expect(screen.queryByTestId('viewer')).not.toBeInTheDocument()
  })

  it('saves edited model tags', async () => {
    renderAt(aModel())
    await screen.findByTestId('viewer')
    const editButtons = screen.getAllByText('Edit')
    await userEvent.click(editButtons[editButtons.length - 1])
    expect(await screen.findByTestId('tag-editor')).toBeInTheDocument()
  })

  it('saves edited folder tags', async () => {
    renderAt(aModel())
    await screen.findByTestId('viewer')
    await userEvent.click(screen.getAllByText('Edit')[0])
    expect(await screen.findByTestId('tag-editor')).toBeInTheDocument()
  })

  it('keeps each tag editor open after a save', async () => {
    renderAt(aModel())
    await screen.findByTestId('viewer')
    for (const [index, url, body] of [
      [0, '/model-folders', { path: 'Goblins', tags: ['orc'] }],
      [-1, '/models/m1', { tags: ['orc'] }],
    ] as const) {
      let saved: (v: object) => void = () => {}
      vi.mocked(api.patch).mockReturnValueOnce(new Promise((r) => (saved = r)) as never)
      await userEvent.click(screen.getAllByText('Edit').at(index)!)
      const editors = screen.getAllByText('save-tags')
      await userEvent.click(editors.at(index)!)
      expect(api.patch).toHaveBeenLastCalledWith(url, body)
      await act(async () => saved({}))
      expect(screen.getAllByText('save-tags')).toHaveLength(editors.length)
    }
  })

  it('offers a player no tag editors', async () => {
    role = 'player'
    renderAt(aModel())
    await screen.findByTestId('viewer')
    expect(screen.queryByText('Edit')).not.toBeInTheDocument()
  })

  it('toggles the explicit flag', async () => {
    renderAt(aModel())
    const box = await screen.findByLabelText('Explicit content')
    await userEvent.click(box)
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('/models/m1', { is_explicit: true }))
  })

  it('says so and leaves the box unticked when the explicit flag fails to save', async () => {
    vi.mocked(api.patch).mockRejectedValueOnce(new Error('Explicit save failed'))
    renderAt(aModel())
    const box = await screen.findByLabelText('Explicit content')
    await userEvent.click(box)
    expect(await screen.findByRole('alert')).toHaveTextContent('Explicit save failed')
    expect(box).not.toBeChecked()
  })

  it('says so and keeps the old support state when the change fails', async () => {
    vi.mocked(api.patch).mockRejectedValueOnce(new Error('Support save failed'))
    renderAt(aModel({ is_supported: null }))
    await userEvent.click(await screen.findByText('Unknown'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Support save failed')
    expect(screen.getByText('Unknown')).toBeInTheDocument()
  })

  it('keeps the tag editor open and says so when the tags fail to save', async () => {
    vi.mocked(api.patch).mockRejectedValueOnce(new Error('Tag save failed'))
    renderAt(aModel())
    await screen.findByTestId('viewer')
    const editButtons = screen.getAllByText('Edit')
    await userEvent.click(editButtons[editButtons.length - 1])
    await userEvent.click(await screen.findByText('save-tags'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Tag save failed')
    expect(screen.getByTestId('tag-editor')).toBeInTheDocument()
    expect(screen.queryByText('orc')).not.toBeInTheDocument()
  })

  it('hides the explicit toggle from a player', async () => {
    role = 'player'
    renderAt(aModel())
    await screen.findByTestId('viewer')
    expect(screen.queryByLabelText('Explicit content')).not.toBeInTheDocument()
  })

  it('shows the folder location', async () => {
    renderAt(aModel())
    expect(await screen.findByText('Goblins')).toBeInTheDocument()
  })

  it('navigates back to the gallery', async () => {
    renderAt(aModel())
    await userEvent.click(await screen.findByLabelText('Back to models'))
    expect(await screen.findByTestId('gallery')).toHaveTextContent('/models|{"restoreView":true}')
  })

  describe('on a phone', () => {
    // The metadata sidebar becomes a toggle-controlled panel rather than a
    // permanent column, so the details it holds are hidden until asked for.
    it('hides the details panel until the toggle is pressed', async () => {
      isMobile = true
      renderAt(aModel())
      await screen.findByTestId('viewer')
      expect(screen.queryByText('12,480')).not.toBeVisible()
    })

    it('reveals the details panel when toggled', async () => {
      isMobile = true
      renderAt(aModel())
      await screen.findByTestId('viewer')
      await userEvent.click(screen.getByTitle('Details'))
      expect(screen.getByText('12,480')).toBeVisible()
    })
  })

  it('favourites the model from the overflow menu', async () => {
    renderAt(aModel())
    // Favourite lives in the overflow menu with campaigns and share links.
    await userEvent.click(await screen.findByRole('button', { name: 'More actions' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Add to favorites' }))
    expect(toggleFavorite).toHaveBeenCalledWith('model', 'm1')
  })

  describe('sibling navigation', () => {
    const SIBLINGS = [
      { id: 'm0', filename: 'a.stl', relative_path: 'models/Goblins/a.stl' },
      {
        id: 'm1',
        filename: 'goblin-archer.stl',
        relative_path: 'models/Goblins/goblin-archer.stl',
      },
      { id: 'm2', filename: 'z.stl', relative_path: 'models/Goblins/z.stl' },
    ]

    // Route by URL: the folder list vs the model itself.
    const renderWithSiblings = (over = {}) => {
      vi.mocked(api.get).mockImplementation((url) => {
        if (url.split('?')[0] === '/models')
          return Promise.resolve({ total: SIBLINGS.length, models: SIBLINGS })
        return Promise.resolve(aModel(over))
      })
      return render(
        <MemoryRouter initialEntries={['/models/m1']}>
          <Routes>
            <Route path="/models/:modelId" element={<ModelDetailView />} />
          </Routes>
        </MemoryRouter>
      )
    }

    it('shows the position of the model within its folder', async () => {
      renderWithSiblings()
      expect(await screen.findByText('2 / 3')).toBeInTheDocument()
    })

    it('steps to the next model with the arrow button', async () => {
      renderWithSiblings()
      await userEvent.click(await screen.findByRole('button', { name: /^Next model/ }))
      expect(navigate).toHaveBeenCalledWith('/models/m2')
    })

    it('steps to the previous model with the arrow button', async () => {
      renderWithSiblings()
      await userEvent.click(await screen.findByRole('button', { name: /^Previous model/ }))
      expect(navigate).toHaveBeenCalledWith('/models/m0')
    })

    it('steps with the arrow keys', async () => {
      renderWithSiblings()
      await screen.findByText('2 / 3')
      await userEvent.keyboard('{ArrowRight}')
      expect(navigate).toHaveBeenCalledWith('/models/m2')
      await userEvent.keyboard('{ArrowLeft}')
      expect(navigate).toHaveBeenCalledWith('/models/m0')
    })

    it('offers no navigation for an archive, which has no viewer pane', async () => {
      renderWithSiblings({ is_archive: true, filename: 'pack.zip' })
      await waitFor(() => expect(screen.queryByTestId('viewer')).not.toBeInTheDocument())
      expect(screen.queryByRole('button', { name: /^Next model/ })).not.toBeInTheDocument()
    })
  })
})

describe('ModelDetailView loading', () => {
  itLoadsOnlyTheCurrentItem({
    base: '/models',
    item: (id, name) => aModel({ id, filename: name }),
    get: vi.mocked(api.get),
    mount: (id) => {
      const router = createMemoryRouter(
        [{ path: '/models/:modelId', element: <ModelDetailView /> }],
        { initialEntries: [`/models/${id}`] }
      )
      render(<RouterProvider router={router} />)
      return (next) => router.navigate(`/models/${next}`)
    },
  })
})
