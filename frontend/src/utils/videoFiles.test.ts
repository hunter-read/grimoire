import { describe, it, expect } from 'vitest'
import { isVideoFilename } from './videoFiles'

describe('isVideoFilename', () => {
  it('knows the animated map and token formats, in any case', () => {
    expect(isVideoFilename('flame.webm')).toBe(true)
    expect(isVideoFilename('Storm.MP4')).toBe(true)
  })

  it('is false for stills, archives and nothing at all', () => {
    expect(isVideoFilename('orc.png')).toBe(false)
    expect(isVideoFilename('pack.webm.zip')).toBe(false)
    expect(isVideoFilename('webm')).toBe(false)
    expect(isVideoFilename(undefined)).toBe(false)
    expect(isVideoFilename(null)).toBe(false)
  })
})
