import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import AudioQueuePanel from './AudioQueuePanel'
import type { AudioTrack } from '../../context/AudioPlayerContext'
import api from '../../api'

vi.mock('../../api', () => ({
  // The panel's save control loads the user's saved sets (useAudioSets).
  default: {
    get: vi.fn(() => Promise.resolve({ sets: [] })),
    post: vi.fn(() => Promise.resolve({ id: 'new' })),
    patch: vi.fn(),
    delete: vi.fn(),
  },
  mediaUrl: (p: string, q?: Record<string, string>) =>
    `http://localhost${p}${q ? `?${new URLSearchParams(q)}` : ''}`,
}))

const jumpTo = vi.fn()
const removeAt = vi.fn()
const moveTrack = vi.fn()
let queue: AudioTrack[] = []
let currentIndex = 0
let isPlaying = true

vi.mock('../../context/AudioPlayerContext', () => ({
  useAudioPlayer: () => ({ queue, currentIndex, isPlaying, jumpTo, removeAt, moveTrack }),
}))

beforeEach(() => {
  vi.clearAllMocks()
  queue = []
  currentIndex = 0
  isPlaying = true
})

describe('AudioQueuePanel', () => {
  it('shows an empty state when the queue is empty', () => {
    queue = []
    render(<AudioQueuePanel />)
    expect(screen.getByText(/queue is empty/i)).toBeInTheDocument()
  })

  it('lists tracks and highlights the current one', () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    currentIndex = 1
    render(<AudioQueuePanel />)
    expect(screen.getByText('First')).toBeInTheDocument()
    expect(screen.getByText('Second')).toBeInTheDocument()
  })

  it('falls back to a label for untitled tracks and renders artwork', () => {
    queue = [{ id: 'a', title: '', artwork: true }]
    const { container } = render(<AudioQueuePanel />)
    expect(screen.getByText(/untitled/i)).toBeInTheDocument()
    expect(container.querySelector('img')?.getAttribute('src')).toContain(
      '/audio/a/artwork?size=thumb'
    )
  })

  it('jumps to a track when its row is clicked', async () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    render(<AudioQueuePanel />)
    await userEvent.click(screen.getByText('Second'))
    expect(jumpTo).toHaveBeenCalledWith(1)
  })

  it('removes a track when its remove button is clicked', async () => {
    queue = [{ id: 'a', title: 'First' }]
    render(<AudioQueuePanel />)
    await userEvent.click(screen.getByRole('button', { name: /remove first from the queue/i }))
    expect(removeAt).toHaveBeenCalledWith(0)
  })

  it('shows the artist when present', () => {
    queue = [{ id: 'a', title: 'First', artist: 'Bardcore' }]
    render(<AudioQueuePanel />)
    expect(screen.getByText('Bardcore')).toBeInTheDocument()
  })

  it('reorders the queue via drag and drop', () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
      { id: 'c', title: 'Third' },
    ]
    const { container } = render(<AudioQueuePanel />)
    const rows = [...container.querySelectorAll('[draggable="true"]')]
    expect(rows).toHaveLength(3)
    // Drag the third row's handle onto the first row.
    fireEvent.dragStart(rows[2])
    const firstRow = rows[0].closest('li')!
    fireEvent.dragOver(firstRow)
    fireEvent.drop(firstRow)
    expect(moveTrack).toHaveBeenCalledWith(2, 0)
  })

  it('is a named region with the tracks as a list, the current one marked', () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    currentIndex = 1
    render(<AudioQueuePanel />)
    expect(screen.getByRole('region', { name: /queue/i })).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getByRole('button', { name: /second/i, current: true })).toBeInTheDocument()
  })

  it('moves a track with the arrow keys on its grip and says where it went', async () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
      { id: 'c', title: 'Third' },
    ]
    render(<AudioQueuePanel />)
    const grip = screen.getByRole('button', { name: 'Move Second' })
    expect(grip).toHaveAccessibleDescription(/up or down arrow/i)
    fireEvent.keyDown(grip, { key: 'ArrowDown' })
    expect(moveTrack).toHaveBeenCalledWith(1, 2)
    expect(await screen.findByText('Moved to position 3 of 3')).toBeInTheDocument()
    fireEvent.keyDown(grip, { key: 'ArrowUp' })
    expect(moveTrack).toHaveBeenCalledWith(1, 0)
  })

  it('does not move a track past either end, or on other keys', () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    render(<AudioQueuePanel />)
    fireEvent.keyDown(screen.getByRole('button', { name: 'Move First' }), { key: 'ArrowUp' })
    fireEvent.keyDown(screen.getByRole('button', { name: 'Move Second' }), { key: 'ArrowDown' })
    fireEvent.keyDown(screen.getByRole('button', { name: 'Move First' }), { key: 'Enter' })
    expect(moveTrack).not.toHaveBeenCalled()
  })

  it('does not call moveTrack when dropped on its own row', () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    const { container } = render(<AudioQueuePanel />)
    const rows = [...container.querySelectorAll('[draggable="true"]')]
    fireEvent.dragStart(rows[0])
    const ownRow = rows[0].closest('li')!
    fireEvent.dragOver(ownRow)
    fireEvent.drop(ownRow)
    expect(moveTrack).not.toHaveBeenCalled()
  })
})

describe('AudioQueuePanel — now playing indicator', () => {
  const twoTracks = () => [
    { id: 'a', title: 'First' },
    { id: 'b', title: 'Second' },
  ]

  it('marks only the current row', () => {
    queue = twoTracks()
    currentIndex = 1
    render(<AudioQueuePanel />)
    expect(screen.getAllByRole('img', { name: /now playing|paused/i })).toHaveLength(1)
  })

  it('animates while playing and freezes when paused', () => {
    queue = twoTracks()
    currentIndex = 0
    const { container, rerender } = render(<AudioQueuePanel />)
    expect(screen.getByRole('img', { name: 'Now playing' })).toBeInTheDocument()
    expect(container.querySelectorAll('.grimoire-eq-bar')).toHaveLength(3)

    isPlaying = false
    rerender(<AudioQueuePanel />)
    expect(screen.getByRole('img', { name: 'Current track, paused' })).toBeInTheDocument()
    expect(container.querySelectorAll('.grimoire-eq-bar')).toHaveLength(0)
  })
})

describe('AudioQueuePanel — saving the queue', () => {
  const saveLabel = 'Save playlist'

  it('offers no save control on an empty queue', () => {
    queue = []
    render(<AudioQueuePanel />)
    expect(screen.queryByRole('button', { name: saveLabel })).toBeNull()
  })

  it('saves the queue in order under the given name', async () => {
    queue = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    const user = userEvent.setup()
    render(<AudioQueuePanel />)

    await user.click(screen.getByRole('button', { name: saveLabel }))
    await user.type(screen.getByLabelText('Name'), 'Storm')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/audio-sets', {
        kind: 'playlist',
        name: 'Storm',
        entries: [{ audio_id: 'a' }, { audio_id: 'b' }],
      })
    )
  })

  it('closes the save dialog on cancel without saving', async () => {
    queue = [{ id: 'a', title: 'First' }]
    const user = userEvent.setup()
    render(<AudioQueuePanel />)

    await user.click(screen.getByRole('button', { name: saveLabel }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(screen.queryByLabelText('Name')).toBeNull()
    expect(api.post).not.toHaveBeenCalled()
  })
})
