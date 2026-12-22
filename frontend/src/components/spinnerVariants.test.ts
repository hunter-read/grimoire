import { describe, it, expect } from 'vitest'
import { spinnerForPath } from './spinnerVariants'

describe('spinnerForPath', () => {
  it.each([
    ['/library', 'spell'],
    ['/library/system/dnd5e', 'spell'],
    ['/library/book/12', 'book'],
    ['/armory', 'swords'],
    ['/armory/system/40k/compendium', 'swords'],
    ['/maps/3', 'map'],
    ['/tokens/editor', 'token'],
    ['/audio', 'audio'],
    ['/models/7', 'model'],
    ['/campaigns/1/overview', 'd20'],
    ['/characters', 'd20'],
    ['/armies', 'd6'],
    ['/leagues/2', 'd6'],
    ['/search', 'book'],
    ['/favorites', 'book'],
    ['/', 'book'],
  ])('%s is %s', (path, variant) => {
    expect(spinnerForPath(path)).toBe(variant)
  })
})
