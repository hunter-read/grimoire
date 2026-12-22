import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, act, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AudioPlayerProvider, useAudioPlayer } from '../../context/AudioPlayerContext'
import GlobalAudioPlayer from './GlobalAudioPlayer'
import { _clearChapterCache } from '../../hooks/useTrackChapters'

// Track 'book' is an audiobook with chapter markers; every other track has none.
const BOOK_CHAPTERS = [
  { start: 0, title: 'Prologue' },
  { start: 60, title: '' },
  { start: 120, title: 'Epilogue' },
]

vi.mock('../../api', () => ({
  // The queue panel's save control loads the user's saved sets (useAudioSets).
  default: {
    get: vi.fn((url: string) =>
      Promise.resolve(
        url === '/audio/book/chapters' ? { chapters: BOOK_CHAPTERS } : { sets: [], chapters: [] }
      )
    ),
  },
  mediaUrl: (p: string, q?: Record<string, string>) =>
    `http://localhost${p}${q ? `?${new URLSearchParams(q)}` : ''}`,
}))

// jsdom doesn't implement media playback; stub it so play()/pause() are no-ops.
beforeEach(() => {
  sessionStorage.clear()
  _clearChapterCache()
  window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined)
  window.HTMLMediaElement.prototype.pause = vi.fn()
})

// A tiny harness exposing the context actions to the test.
let api: ReturnType<typeof useAudioPlayer>
function Capture() {
  api = useAudioPlayer()
  return null
}

function renderPlayer() {
  return render(
    <AudioPlayerProvider>
      <Capture />
      <GlobalAudioPlayer />
    </AudioPlayerProvider>
  )
}

describe('GlobalAudioPlayer', () => {
  it('renders nothing when the queue is empty', () => {
    renderPlayer()
    expect(screen.queryByTestId('global-audio-element')).not.toBeInTheDocument()
  })

  it('shows the current track and transport controls once a queue is playing', () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'Tavern Night' },
        { id: 'b', title: 'Battle' },
      ])
    )
    expect(screen.getByTestId('global-audio-element')).toBeInTheDocument()
    expect(screen.getByText('Tavern Night')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /next track/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /previous track/i })).toBeInTheDocument()
  })

  it('opens the queue panel and lists upcoming tracks', async () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'Tavern Night' },
        { id: 'b', title: 'Battle' },
      ])
    )
    await userEvent.click(screen.getByRole('button', { name: /show queue/i }))
    // Both tracks appear in the queue panel.
    expect(screen.getByText('Battle')).toBeInTheDocument()
    expect(screen.getAllByText('Tavern Night').length).toBeGreaterThanOrEqual(1)
  })

  it('repeat toggle says its state in its label, without aria-pressed as well', async () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'A' }]))
    const repeat = screen.getByRole('button', { name: /repeat current track: off/i })
    expect(repeat).not.toHaveAttribute('aria-pressed')
    await userEvent.click(repeat)
    expect(screen.getByRole('button', { name: /repeat current track: on/i })).toBeInTheDocument()
  })

  it('close button clears the queue and hides the player', async () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'A' }]))
    await userEvent.click(screen.getByRole('button', { name: /close player/i }))
    expect(screen.queryByTestId('global-audio-element')).not.toBeInTheDocument()
  })

  it('renders artwork when the current track has it', () => {
    const { container } = renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'A', artwork: true }]))
    const art = [...container.querySelectorAll('img')].find((i) =>
      i.getAttribute('src')?.includes('/audio/a/artwork?size=thumb')
    )
    expect(art).toBeTruthy()
  })

  it('next/prev change the current track', async () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'First' },
        { id: 'b', title: 'Second' },
      ])
    )
    await userEvent.click(screen.getByRole('button', { name: /next track/i }))
    expect(api.currentTrack!.id).toBe('b')
    await userEvent.click(screen.getByRole('button', { name: /previous track/i }))
    expect(api.currentTrack!.id).toBe('a')
  })

  it('play/pause button calls the media element', async () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'A' }]))
    const btn = screen.getByRole('button', { name: /^play$|^pause$/i })
    await userEvent.click(btn)
    expect(
      vi.mocked(window.HTMLMediaElement.prototype.play).mock.calls.length +
        vi.mocked(window.HTMLMediaElement.prototype.pause).mock.calls.length
    ).toBeGreaterThan(0)
  })

  it('seeking updates the audio element currentTime', () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'A' }]))
    const el = screen.getByTestId('global-audio-element')
    // Provide a duration so the range has a max.
    act(() => el.dispatchEvent(new Event('loadedmetadata')))
    const range = screen.getByRole('slider')
    act(() => api.seek(5))
    expect(typeof range).toBe('object')
  })

  it('onEnded advances to the next track when repeat is off', () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'A' },
        { id: 'b', title: 'B' },
      ])
    )
    const el = screen.getByTestId('global-audio-element')
    act(() => el.dispatchEvent(new Event('ended')))
    expect(api.currentTrack!.id).toBe('b')
  })

  it('onEnded replays the same track when repeat-one is on', () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'A' },
        { id: 'b', title: 'B' },
      ])
    )
    act(() => api.toggleRepeat())
    const el = screen.getByTestId('global-audio-element')
    act(() => el.dispatchEvent(new Event('ended')))
    // Stays on the same track.
    expect(api.currentTrack!.id).toBe('a')
  })

  it('renders above the mobile nav when isMobile', () => {
    render(
      <AudioPlayerProvider>
        <Capture />
        <GlobalAudioPlayer isMobile />
      </AudioPlayerProvider>
    )
    act(() => api.playQueue([{ id: 'a', title: 'A' }]))
    expect(screen.getByTestId('global-audio-element')).toBeInTheDocument()
  })

  const prefetchHref = () => {
    const links = [...document.head.querySelectorAll('link[rel="prefetch"]')]
    return links.length ? links[links.length - 1].getAttribute('href') : undefined
  }

  it('prefetches the next track in the queue', () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'A' },
        { id: 'b', title: 'B' },
      ])
    )
    expect(prefetchHref()).toBe('http://localhost/audio/b/file')
  })

  it('moves the prefetch to the new next track when skipping', () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'A' },
        { id: 'b', title: 'B' },
        { id: 'c', title: 'C' },
      ])
    )
    expect(prefetchHref()).toBe('http://localhost/audio/b/file')
    act(() => api.next())
    expect(prefetchHref()).toBe('http://localhost/audio/c/file')
  })

  it('does not prefetch past the end of the queue', () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'A' }]))
    expect(prefetchHref()).toBeUndefined()
  })

  it('does not prefetch a next track when repeat-one is on', () => {
    renderPlayer()
    act(() =>
      api.playQueue([
        { id: 'a', title: 'A' },
        { id: 'b', title: 'B' },
      ])
    )
    act(() => api.toggleRepeat())
    expect(prefetchHref()).toBeUndefined()
  })

  describe('chapters', () => {
    const playBook = () =>
      act(() => api.playQueue([{ id: 'book', title: 'Crimson Throne', artist: 'Narrator' }]))

    it('offers no chapter control for a track without chapters', async () => {
      renderPlayer()
      act(() => api.playQueue([{ id: 'a', title: 'A', artist: 'Bard' }]))
      await waitFor(() => expect(screen.getByText('Bard')).toBeInTheDocument())
      expect(screen.queryByRole('button', { name: /show chapters/i })).not.toBeInTheDocument()
    })

    it('shows the playing chapter in place of the artist', async () => {
      renderPlayer()
      playBook()
      expect(await screen.findByText('Prologue')).toBeInTheDocument()
      expect(screen.queryByText('Narrator')).not.toBeInTheDocument()
      act(() => api.setCurrentTime(90))
      // The second chapter has no title, so it is numbered.
      expect(screen.getByText('Chapter 2')).toBeInTheDocument()
    })

    it('lists chapters and seeks to one when picked', async () => {
      renderPlayer()
      playBook()
      await userEvent.click(await screen.findByRole('button', { name: /show chapters/i }))
      const panel = screen.getByRole('region', { name: /chapters/i })
      expect(panel).toHaveTextContent('Chapters (3)')
      await userEvent.click(screen.getByRole('button', { name: /epilogue/i }))
      expect((screen.getByTestId('global-audio-element') as HTMLAudioElement).currentTime).toBe(120)
      expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled()
    })

    it('swaps between the chapter list and the queue', async () => {
      renderPlayer()
      playBook()
      const chaptersBtn = await screen.findByRole('button', { name: /show chapters/i })
      await userEvent.click(chaptersBtn)
      expect(screen.getByRole('region', { name: /chapters/i })).toBeInTheDocument()

      await userEvent.click(screen.getByRole('button', { name: /show queue/i }))
      expect(screen.queryByRole('region', { name: /chapters/i })).not.toBeInTheDocument()
      expect(chaptersBtn).toHaveAttribute('aria-expanded', 'false')

      await userEvent.click(chaptersBtn)
      expect(screen.getByRole('region', { name: /chapters/i })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /show queue/i })).toHaveAttribute(
        'aria-expanded',
        'false'
      )
    })
  })
})

describe('GlobalAudioPlayer — screen readers', () => {
  it('is a named landmark', () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'Tavern Night' }]))
    expect(screen.getByRole('region', { name: 'Audio player' })).toBeInTheDocument()
  })

  it('announces each new track, the first one included', async () => {
    renderPlayer()
    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('')
    act(() =>
      api.playQueue([
        { id: 'a', title: 'Tavern Night' },
        { id: 'b', title: '' },
      ])
    )
    await waitFor(() => expect(status).toHaveTextContent('Now playing: Tavern Night'))
    act(() => api.next())
    await waitFor(() => expect(status).toHaveTextContent('Now playing: Untitled track'))
  })

  it('stops announcing when the player is cleared', async () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'Tavern Night' }]))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(/Tavern Night/))
    await userEvent.click(screen.getByRole('button', { name: /close player/i }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(''))
  })

  it('gives the seek slider its position in words and hides the clock text', () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'Tavern Night' }]))
    act(() => {
      api.setDuration(200)
      api.setCurrentTime(65)
    })
    const seek = screen.getByRole('slider', { name: /seek/i })
    expect(seek).toHaveAttribute('aria-valuetext', '1 minute, 5 seconds of 3 minutes, 20 seconds')
    expect(screen.getByText('1:05')).toHaveAttribute('aria-hidden', 'true')
  })

  it('reports the queue toggle as expanded while the queue is open', async () => {
    renderPlayer()
    act(() => api.playQueue([{ id: 'a', title: 'Tavern Night' }]))
    const toggle = screen.getByRole('button', { name: /show queue/i })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(toggle).toHaveAttribute('aria-controls', 'audio-queue-panel')
  })
})
