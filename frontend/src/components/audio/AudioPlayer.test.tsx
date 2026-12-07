import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import AudioPlayer from './AudioPlayer'

const playQueue = vi.fn()
const playNext = vi.fn()
const togglePlay = vi.fn()
let isCurrentReturn = false
let isPlayingReturn = false
let inQueueReturn = false
let currentTimeReturn = 0
let durationReturn = 0

vi.mock('../../context/AudioPlayerContext', () => ({
  useAudioPlayer: () => ({
    playQueue,
    playNext,
    togglePlay,
    isCurrent: () => isCurrentReturn,
    isPlayingId: () => isPlayingReturn,
    inQueue: () => inQueueReturn,
  }),
}))
vi.mock('../../context/AudioPositionContext', () => ({
  useAudioPosition: () => ({ currentTime: currentTimeReturn, duration: durationReturn }),
}))

describe('AudioPlayer (controller)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    isCurrentReturn = false
    isPlayingReturn = false
    inQueueReturn = false
    currentTimeReturn = 0
    durationReturn = 0
  })

  it('renders a play button named for its track', () => {
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} />)
    expect(screen.getByRole('button', { name: 'Play Tavern' })).toBeInTheDocument()
  })

  it('names the pause button for its track while it plays', () => {
    isCurrentReturn = true
    isPlayingReturn = true
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} />)
    expect(screen.getByRole('button', { name: 'Pause Tavern' })).toBeInTheDocument()
  })

  it('falls back to a generic name for an untitled track', () => {
    render(<AudioPlayer track={{ id: 'a1' }} />)
    expect(screen.getByRole('button', { name: 'Play Untitled track' })).toBeInTheDocument()
  })

  it('starts a single-track queue when the track is not current', async () => {
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} />)
    await userEvent.click(screen.getByRole('button', { name: /play/i }))
    expect(playQueue).toHaveBeenCalledWith([{ id: 'a1', title: 'Tavern' }])
  })

  it('toggles play/pause when the track is already current', async () => {
    isCurrentReturn = true
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} />)
    await userEvent.click(screen.getByRole('button', { name: /play|pause/i }))
    expect(togglePlay).toHaveBeenCalled()
    expect(playQueue).not.toHaveBeenCalled()
  })

  it('renders a Play Next button and queues the track when clicked', async () => {
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} showPlayNext />)
    await userEvent.click(screen.getByRole('button', { name: /play tavern next/i }))
    expect(playNext).toHaveBeenCalledWith({ id: 'a1', title: 'Tavern' })
  })

  it('shows a queued state and does not queue the same track twice', async () => {
    inQueueReturn = true
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} showPlayNext />)

    // Mirrors AddToSoundboardButton: the control stays put and flips to a
    // checked state rather than disappearing.
    const queued = screen.getByRole('button', { name: /in the queue/i })
    expect(queued).toHaveAttribute('aria-disabled', 'true')
    expect(screen.queryByRole('button', { name: /play tavern next/i })).toBeNull()

    await userEvent.click(queued)
    expect(playNext).not.toHaveBeenCalled()
  })

  it('leaves Play Next active for a track that is not queued', () => {
    inQueueReturn = false
    render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} showPlayNext />)
    const btn = screen.getByRole('button', { name: /play tavern next/i })
    expect(btn).not.toHaveAttribute('aria-disabled')
  })

  it('renders nothing without a valid track', () => {
    const { container } = render(<AudioPlayer track={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  describe('progress ring', () => {
    const wrapper = (container: HTMLElement) => container.firstChild as HTMLElement
    const ring = () => screen.getByTestId('audio-progress-ring')

    it('draws no ring for a track that is not current', () => {
      currentTimeReturn = 30
      durationReturn = 60
      render(<AudioPlayer track={{ id: 'a1' }} />)
      expect(screen.queryByTestId('audio-progress-ring')).toBeNull()
    })

    it('sweeps the ring to the fraction of the track played', () => {
      isCurrentReturn = true
      currentTimeReturn = 30
      durationReturn = 120
      render(<AudioPlayer track={{ id: 'a1' }} />)
      // 25% played → a quarter turn.
      expect(ring().style.background).toContain('90deg')
    })

    it('leaves the ring empty when the duration is not known yet', () => {
      isCurrentReturn = true
      currentTimeReturn = 5
      durationReturn = 0
      render(<AudioPlayer track={{ id: 'a1' }} />)
      expect(ring().style.background).toContain('0deg')
    })

    it('clamps progress past the end of the track to a full ring', () => {
      isCurrentReturn = true
      currentTimeReturn = 130
      durationReturn = 120
      render(<AudioPlayer track={{ id: 'a1' }} />)
      expect(ring().style.background).toContain('360deg')
    })

    it('keeps the button mounted, and so focused, when its track becomes current', () => {
      const { rerender } = render(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} />)
      const button = screen.getByRole('button', { name: 'Play Tavern' })
      button.focus()
      isCurrentReturn = true
      rerender(<AudioPlayer track={{ id: 'a1', title: 'Tavern' }} />)
      expect(ring()).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Play Tavern' })).toBe(button)
      expect(button).toHaveFocus()
    })

    it('insets the button so the ring stays visible around it', () => {
      isCurrentReturn = true
      durationReturn = 60
      const { container } = render(<AudioPlayer track={{ id: 'a1' }} size={44} />)
      // size 44 − 2×round(44×0.07) → 44 − 6.
      expect(screen.getByRole('button', { name: /play/i })).toHaveStyle({
        width: '38px',
        height: '38px',
      })
      expect(wrapper(container)).toHaveStyle({ width: '44px', height: '44px' })
      expect(ring().parentElement).toBe(wrapper(container))
    })
  })
})
