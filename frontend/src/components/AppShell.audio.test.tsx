import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, act, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import type { ReactNode } from 'react'
import AppShell from './AppShell'
import { AudioPlayerProvider, useAudioPlayer } from '../context/AudioPlayerContext'

// The real audio provider and the real docked player, around the real shell:
// only the shell's unrelated neighbours (sidebar, API, auth) are stubbed. This
// is the tree App builds, so a timeupdate travels the path it does in the app.

const counts = vi.hoisted(() => ({ shell: 0, view: 0 }))

vi.mock('../api', () => ({
  default: { get: vi.fn().mockResolvedValue({}) },
  settings: { getUi: vi.fn().mockResolvedValue({ hide_audio: false }) },
  mediaUrl: (path: string) => `http://localhost${path}`,
}))
vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: { role: 'admin' }, logout: vi.fn() }),
}))
vi.mock('../context/UISettingsContext', () => ({
  UISettingsProvider: ({ children }: { children?: ReactNode }) => children,
}))
// Called once per AppShell render, so it doubles as the shell's render counter.
vi.mock('../hooks/useScrollRestoration', () => ({
  default: () => {
    counts.shell++
    return { current: null }
  },
}))
vi.mock('./Sidebar', () => ({ default: () => <nav>sidebar</nav> }))
vi.mock('./MobileSidebar', () => ({ default: () => <nav>mobile-nav</nav> }))
vi.mock('./campaigns/PendingInvitesBanner', () => ({ default: () => null }))
// The routed view reads the player context, as WikiView and the media views
// do, and counts its renders.
vi.mock('../views/AudioView', async () => {
  const ctx = await import('../context/AudioPlayerContext')
  return {
    default: function AudioView() {
      counts.view++
      const { playQueue } = ctx.useAudioPlayer()
      return (
        <button type="button" onClick={() => playQueue([{ id: 'a', title: 'Tavern Night' }])}>
          play tavern
        </button>
      )
    },
  }
})

let player: ReturnType<typeof useAudioPlayer>
function Capture() {
  player = useAudioPlayer()
  return null
}

const flush = () => act(async () => {})

beforeEach(() => {
  counts.shell = 0
  counts.view = 0
  sessionStorage.clear()
  window.innerWidth = 1200
  window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined)
  window.HTMLMediaElement.prototype.pause = vi.fn()
})

describe('AppShell during audio playback', () => {
  it('does not re-render when the playback position changes, while the player bar does', async () => {
    render(
      <MemoryRouter initialEntries={['/audio']}>
        <AudioPlayerProvider>
          <Capture />
          <AppShell />
        </AudioPlayerProvider>
      </MemoryRouter>
    )
    expect(await screen.findByRole('button', { name: 'play tavern' })).toBeInTheDocument()

    // Starting a track changes the queue, which the shell does read - so the
    // counter is live, and it is the position alone that must not move it.
    const beforeQueue = counts.shell
    fireEvent.click(screen.getByRole('button', { name: 'play tavern' }))
    await flush()
    expect(player.currentTrack?.id).toBe('a')
    expect(counts.shell).toBeGreaterThan(beforeQueue)

    const el = screen.getByTestId('global-audio-element') as HTMLAudioElement
    Object.defineProperty(el, 'duration', { configurable: true, value: 300 })
    fireEvent.loadedMetadata(el)
    await flush()
    expect(screen.getByText('5:00')).toBeInTheDocument()

    const shellRenders = counts.shell
    const viewRenders = counts.view
    for (const t of [1, 2, 65]) {
      el.currentTime = t
      fireEvent.timeUpdate(el)
    }
    await flush()

    // The player bar shows the new position...
    expect(screen.getByText('1:05')).toBeInTheDocument()
    expect(screen.getByRole('slider')).toHaveValue('65')
    // ...and neither the shell nor its routed view rendered for it.
    expect(counts.shell).toBe(shellRenders)
    expect(counts.view).toBe(viewRenders)
  })
})
