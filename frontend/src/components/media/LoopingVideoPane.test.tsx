import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import LoopingVideoPane from './LoopingVideoPane'

vi.mock('../../api', () => ({
  default: { get: vi.fn() },
  mediaUrl: (p: string) => `http://localhost${p}`,
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))

const video = () => document.querySelector('video')!

describe('LoopingVideoPane', () => {
  it('streams the original file and loops muted for a battlemap', () => {
    render(<LoopingVideoPane collection="maps" id="m1" filename="storm.webm" />)
    const el = video()
    expect(el.getAttribute('src')).toContain('/maps/m1/file')
    expect(el.loop).toBe(true)
    expect(el.muted).toBe(true)
    expect(el.hasAttribute('controls')).toBe(true)
  })

  it('spins until the video has data, then reveals it', () => {
    render(<LoopingVideoPane collection="maps" id="m1" filename="storm.webm" />)
    expect(screen.getByRole('status')).toBeTruthy()
    expect(video().style.opacity).toBe('0')

    fireEvent.loadedData(video())

    expect(screen.queryByRole('status')).toBeNull()
    expect(video().style.opacity).toBe('1')
  })

  it('reports an unplayable video', () => {
    render(<LoopingVideoPane collection="maps" id="m1" filename="storm.webm" />)
    fireEvent.error(video())
    expect(screen.getByText('maps.detail.videoFailed')).toBeTruthy()
  })

  it('resets to loading when switching maps', () => {
    const { rerender } = render(<LoopingVideoPane collection="maps" id="m1" filename="a.webm" />)
    fireEvent.loadedData(video())
    rerender(<LoopingVideoPane collection="maps" id="m2" filename="b.mp4" />)
    expect(screen.getByRole('status')).toBeTruthy()
  })

  it('waits for play instead of autoplaying under reduced motion', () => {
    const original = window.matchMedia
    window.matchMedia = vi
      .fn()
      .mockReturnValue({ matches: true }) as unknown as typeof window.matchMedia
    try {
      const { container } = render(
        <LoopingVideoPane
          collection="maps"
          id="v1"
          filename="river_loop.webm"
          isMobilePhone={false}
        />
      )
      const video = container.querySelector('video')!
      expect(video.autoplay).toBe(false)
      expect(video).toHaveAttribute('aria-label', 'river loop')
    } finally {
      window.matchMedia = original
    }
  })
})

describe('LoopingVideoPane for a token', () => {
  it('streams the token file, looping and muted', () => {
    render(<LoopingVideoPane collection="tokens" id="t1" filename="flame_dragon.webm" />)
    const el = video()
    expect(el.getAttribute('src')).toContain('/tokens/t1/file')
    expect(el.loop).toBe(true)
    expect(el.muted).toBe(true)
    expect(el).toHaveAttribute('aria-label', 'flame dragon')
    expect(screen.getByText('tokens.detail.loading')).toBeTruthy()
  })

  it('reports an unplayable token in its own words', () => {
    render(<LoopingVideoPane collection="tokens" id="t1" filename="flame.webm" />)
    fireEvent.error(video())
    expect(screen.getByText('tokens.detail.videoFailed')).toBeTruthy()
  })
})
