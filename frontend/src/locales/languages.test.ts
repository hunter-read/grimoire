import { describe, expect, it } from 'vitest'
import { LANGUAGE_NAMES } from './languages'

const files = import.meta.glob<{
  _meta?: { nativeName?: string }
  app: { subtitle: string }
}>('./*.json', {
  import: 'default',
  eager: true,
})
const fromFiles = Object.fromEntries(
  Object.entries(files).map(([path, data]) => [
    path.match(/\.\/(.+)\.json$/)![1],
    data._meta?.nativeName,
  ])
)

describe('LANGUAGE_NAMES', () => {
  it('lists every locale file under the name its _meta gives it', () => {
    expect(LANGUAGE_NAMES).toEqual(fromFiles)
  })
})

const subtitles = Object.entries(files).map(([path, data]) => [path, data.app.subtitle] as const)

describe('app.subtitle', () => {
  // The sidebar gives the subtitle about 127px of spaced capitals. A longer
  // unbroken word ("SPELLENBIBLIOTHEEK") outgrows it in a fallback font and
  // splits at a letter, so a long compound carries a soft hyphen (\u00ad)
  // where it may break: "SPELLEN- / BIBLIOTHEEK".
  it.each(subtitles)('%s breaks into pieces of 12 letters or fewer', (_, text) => {
    for (const piece of text.split(/[\s\u00ad]+/)) expect(piece.length).toBeLessThanOrEqual(12)
  })
})
