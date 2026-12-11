/**
 * Picking an animated token as the editor's art (issue #1083): a canvas cannot
 * draw a video, so the editor frames the still the gallery shows for it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

const navigate = vi.fn()
let routeParams: Record<string, string> = {}
let routeState: Record<string, string> = {}

vi.mock('react-router-dom', () => ({
  useNavigate: () => navigate,
  useParams: () => routeParams,
  useLocation: () => ({ state: routeState }),
}))

vi.mock('../../../lib/tokenCompositor', () => ({
  OUTPUT_SIZES: [140, 256, 512, 1024],
  DEFAULT_TRANSFORM: {
    scale: 1,
    offsetX: 0,
    offsetY: 0,
    rotation: 0,
    flipX: false,
    flipY: false,
  },
  loadImage: vi.fn(),
  composeToBlob: vi.fn(),
  renderPreview: vi.fn(),
}))

vi.mock('../../../api', () => ({
  campaigns: {
    uploadMemberArt: vi.fn(),
    uploadMemberToken: vi.fn(),
    uploadOwnerToken: vi.fn(),
    list: vi.fn(),
    get: vi.fn(),
    listCategories: vi.fn(),
  },
  imageSources: { thumbUrl: (type: string, id: string) => `/api/${type}/${id}/thumb` },
  mediaUrl: (path: string) => `/api${path}`,
}))

vi.mock('../../../context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'user-me' } }),
}))

vi.mock('./frames', () => ({
  fetchFrames: vi.fn().mockResolvedValue([]),
  frameUrl: (id: string) => `/frames/${id}.svg`,
  groupFrames: () => [],
  frameLabel: (frame: { name?: string } | null) => frame?.name || '',
  frameIsRecolourable: (id: unknown) => String(id).startsWith('generic:'),
  BUILTIN_FRAMES: [],
  GENERIC_FRAMES: [],
  isBuiltinFrame: (id: unknown) => String(id).startsWith('builtin:'),
  frameFamily: () => null,
}))

vi.mock('../../../lib/frameMask', () => ({
  frameApertureMask: vi.fn(() => null),
}))

// The picker itself is tested on its own; here it only hands a pick back.
vi.mock('./TokenSourcePicker', () => ({
  default: ({ onPickSource }: { onPickSource: (pick: object) => void }) => (
    <div>
      <button
        type="button"
        onClick={() =>
          onPickSource({
            source_type: 'token',
            source_id: 'anim1',
            name: 'flame.webm',
            preview: null,
          })
        }
      >
        pick-video
      </button>
      <button
        type="button"
        onClick={() =>
          onPickSource({
            source_type: 'token',
            source_id: 'still1',
            name: 'orc.png',
            preview: null,
          })
        }
      >
        pick-still
      </button>
    </div>
  ),
}))

import { loadImage } from '../../../lib/tokenCompositor'
import type { LoadedImage } from '../../../lib/tokenCompositor'
import TokenEditorView from './TokenEditorView'

const loaded = { image: {}, width: 800, height: 600, intrinsic: true } as LoadedImage

beforeEach(() => {
  vi.clearAllMocks()
  routeParams = {}
  routeState = {}
  vi.mocked(loadImage).mockResolvedValue(loaded)
})

describe('picking the art', () => {
  it('frames an animated token from its thumbnail', async () => {
    render(<TokenEditorView />)
    await userEvent.click(await screen.findByRole('button', { name: 'pick-video' }))
    await waitFor(() => expect(loadImage).toHaveBeenCalledWith('/api/token/anim1/thumb'))
  })

  it('frames an animated token opened by URL from its thumbnail', async () => {
    routeParams = { tokenId: 'anim1' }
    // The file is a video, which will not decode as an image.
    vi.mocked(loadImage).mockRejectedValueOnce(new Error('not an image'))
    render(<TokenEditorView />)
    await waitFor(() => expect(loadImage).toHaveBeenCalledWith('/api/token/anim1/thumb'))
    expect(loadImage).toHaveBeenNthCalledWith(1, '/api/tokens/anim1/file')
    await screen.findByTestId('token-editor-canvas')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('frames a token opened by URL from its file when it decodes', async () => {
    routeParams = { tokenId: 'still1' }
    render(<TokenEditorView />)
    await screen.findByTestId('token-editor-canvas')
    expect(loadImage).toHaveBeenCalledTimes(1)
    expect(loadImage).toHaveBeenCalledWith('/api/tokens/still1/file')
  })

  it('frames a still token from its file', async () => {
    render(<TokenEditorView />)
    await userEvent.click(await screen.findByRole('button', { name: 'pick-still' }))
    await waitFor(() => expect(loadImage).toHaveBeenCalledWith('/api/tokens/still1/file'))
  })
})
