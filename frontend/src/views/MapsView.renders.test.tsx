import { describe, it, expect, vi, type Mock } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MapsView from './MapsView'
import api from '../api'
import { fakeMediaGet } from '../test/fakeBrowseApi'

vi.mock('../api', () => ({
  default: { get: vi.fn() },
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
  mediaUrl: (path: string) => path,
}))
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: { id: 'u1', role: 'gm' } }) }))
vi.mock('../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false }),
}))
const player = vi.hoisted(() => ({ isCurrent: () => false, isPlayingId: () => false }))
vi.mock('../context/AudioPlayerContext', () => ({ useAudioPlayer: () => player }))

// Every folder drawn in full draws one of these, so it counts their renders.
const drawn = vi.hoisted(() => ({ folders: [] as string[] }))
vi.mock('../components/RescanButton', () => ({
  default: ({ scope }: { scope: string }) => {
    drawn.folders.push(scope)
    return null
  },
}))

const FOLDERS = Array.from(
  { length: 40 },
  (_, i) => `Folder ${String.fromCharCode(65 + (i % 26))}${i}`
)

describe('MapsView with many folders', () => {
  it('draws only the folder that is opened, loaded or closed again', async () => {
    vi.mocked(api.get as unknown as Mock).mockImplementation(
      fakeMediaGet({
        listUrl: '/maps',
        collection: 'maps',
        foldersUrl: '/map-folders',
        items: FOLDERS.map((f, i) => ({
          id: `m${i}`,
          filename: `${i}.png`,
          relative_path: `maps/${f}/${i}.png`,
          tags: [],
        })),
        folders: [{ path: FOLDERS[0], tags: ['tagged'] }],
        fallback: (url: string) => {
          if (url.startsWith('/saved-filters')) return Promise.resolve({ filters: [] })
          if (url.startsWith('/pins'))
            return Promise.resolve({
              pins: [{ id: 'p', collection: 'maps', target: 'Kept Close' }],
            })
          return Promise.resolve({})
        },
      })
    )
    render(
      <MemoryRouter initialEntries={['/maps']}>
        <MapsView />
      </MemoryRouter>
    )
    await waitFor(() => expect(new Set(drawn.folders).size).toBe(40))
    // The pins and the folder tags each redraw every folder when they arrive, which
    // may be after the folders are first drawn: count from when both are shown.
    await screen.findByText('Kept Close')
    await screen.findByText('Tagged')
    const folder = screen.getByRole('button', { name: 'Folder D3' })

    drawn.folders = []
    fireEvent.click(folder)
    await waitFor(() => expect(screen.queryByTestId('load-more')).toBeInTheDocument())
    await waitFor(() =>
      expect(vi.mocked(api.get)).toHaveBeenCalledWith(expect.stringContaining('folder=Folder'))
    )
    await waitFor(() => expect(drawn.folders.length).toBeGreaterThan(1))
    fireEvent.click(folder)
    expect(folder).toHaveAttribute('aria-expanded', 'false')
    expect(new Set(drawn.folders)).toEqual(new Set(['maps/Folder D3']))
  })
})
