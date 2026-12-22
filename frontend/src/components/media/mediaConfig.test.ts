import { describe, it, expect } from 'vitest'
import {
  MEDIA_CONFIGS,
  getFolderPath,
  getTopFolder,
  getSubPath,
  getFolderAncestors,
  getEffectiveTags,
  libraryPathOf,
  shelfOf,
} from './mediaConfig'

describe('MEDIA_CONFIGS', () => {
  it('defines map, token, and audio configs', () => {
    expect(MEDIA_CONFIGS.map.type).toBe('map')
    expect(MEDIA_CONFIGS.token.type).toBe('token')
    expect(MEDIA_CONFIGS.audio.type).toBe('audio')
  })

  it('audio config exposes file/artwork urls and an artwork thumbnail flag', () => {
    const a = MEDIA_CONFIGS.audio
    expect(a.audioFileUrl?.('x')).toBe('/audio/x/file')
    expect(a.thumbnailUrl('x')).toBe('/audio/x/artwork?size=thumb')
    expect(a.thumbnailFlag).toBe('has_artwork')
    expect(a.itemUrl('x')).toBe('/audio/x')
    expect(a.detailPath('x')).toBe('/audio/x')
    expect(a.archiveType).toBe('audio_folder')
  })

  it('map/token configs have no audioFileUrl', () => {
    expect(MEDIA_CONFIGS.map.audioFileUrl).toBeUndefined()
    expect(MEDIA_CONFIGS.token.audioFileUrl).toBeUndefined()
  })

  it('map and token url builders produce the expected paths', () => {
    const m = MEDIA_CONFIGS.map
    expect(m.itemUrl('x')).toBe('/maps/x')
    expect(m.thumbnailUrl('x')).toBe('/maps/x/thumbnail')
    expect(m.detailPath('x')).toBe('/maps/x')
    const tk = MEDIA_CONFIGS.token
    expect(tk.itemUrl('y')).toBe('/tokens/y')
    expect(tk.thumbnailUrl('y')).toBe('/tokens/y/thumbnail')
    expect(tk.detailPath('y')).toBe('/tokens/y')
  })
})

describe('folder path helpers', () => {
  const item = (rp: string) => ({ relative_path: rp })

  it('getFolderPath drops the collection prefix and filename', () => {
    expect(getFolderPath(item('audio/Ambient/Sub/track.mp3'))).toBe('Ambient/Sub')
  })

  it('getTopFolder returns the first folder or (Root)', () => {
    expect(getTopFolder(item('audio/Ambient/track.mp3'))).toBe('Ambient')
    expect(getTopFolder(item('audio/track.mp3'))).toBe('(Root)')
  })

  it('getSubPath returns the path below the top folder', () => {
    expect(getSubPath(item('audio/Ambient/Sub/track.mp3'))).toBe('Sub')
    expect(getSubPath(item('audio/Ambient/track.mp3'))).toBe('')
  })

  it('handles backslash separators', () => {
    expect(getTopFolder(item('audio\\Ambient\\track.mp3'))).toBe('Ambient')
  })
})

describe('getFolderAncestors', () => {
  const item = (rp: string) => ({ relative_path: rp })

  it('lists every folder from the item up to the top level', () => {
    expect(getFolderAncestors(item('maps/Fall Of Blackbottom/Alleyways/Map1.png'))).toEqual([
      'Fall Of Blackbottom/Alleyways',
      'Fall Of Blackbottom',
    ])
  })

  it('returns the single folder for a shallow item', () => {
    expect(getFolderAncestors(item('maps/Fall Of Blackbottom/Map1.png'))).toEqual([
      'Fall Of Blackbottom',
    ])
  })

  it('returns nothing for an item at the collection root', () => {
    expect(getFolderAncestors(item('maps/Map1.png'))).toEqual([])
  })

  it('handles backslash separators', () => {
    expect(getFolderAncestors(item('maps\\Town\\Inn\\Map1.png'))).toEqual(['Town/Inn', 'Town'])
  })
})

describe('getEffectiveTags', () => {
  const nested = { relative_path: 'maps/Fall Of Blackbottom/Alleyways/Map1.png', tags: ['night'] }

  it('inherits a tag set on an ancestor folder', () => {
    expect(getEffectiveTags(nested, { 'Fall Of Blackbottom': ['urban'] })).toEqual([
      'night',
      'urban',
    ])
  })

  it('combines the item, its own folder, and every folder above it', () => {
    const tags = getEffectiveTags(nested, {
      'Fall Of Blackbottom': ['urban'],
      'Fall Of Blackbottom/Alleyways': ['cramped'],
    })
    expect(tags).toEqual(['night', 'cramped', 'urban'])
  })

  it('de-duplicates case-insensitively, keeping the first casing seen', () => {
    expect(getEffectiveTags(nested, { 'Fall Of Blackbottom': ['Night', 'urban'] })).toEqual([
      'night',
      'urban',
    ])
  })

  it('ignores folder tags that belong to an unrelated folder', () => {
    expect(getEffectiveTags(nested, { Elsewhere: ['desert'] })).toEqual(['night'])
  })

  it('returns just the item tags when no folder tags are given', () => {
    expect(getEffectiveTags(nested)).toEqual(['night'])
  })
})

describe('book shelf folders (issue #1008)', () => {
  const item = (rp: string) => ({ relative_path: rp })

  it('shelfOf names the book collection a path starts in', () => {
    expect(shelfOf('books/D&D 5e/Maps/cave.png')).toBe('books')
    expect(shelfOf('Books/D&D 5e/Maps')).toBe('books')
    expect(shelfOf('armoury\\40k\\Maps\\a.png')).toBe('armory')
    expect(shelfOf('armory')).toBe('armory')
    expect(shelfOf('maps/Swamps/fen.jpg')).toBeNull()
    expect(shelfOf('Swamps')).toBeNull()
    expect(shelfOf(null)).toBeNull()
  })

  it("keeps a shelf item's whole folder path", () => {
    const shelved = item('books/D&D 5e/Maps/Caves/cave.png')
    expect(getFolderPath(shelved)).toBe('books/D&D 5e/Maps/Caves')
    expect(getTopFolder(shelved)).toBe('books')
    expect(getSubPath(shelved)).toBe('D&D 5e/Maps/Caves')
    expect(getFolderAncestors(shelved)).toEqual([
      'books/D&D 5e/Maps/Caves',
      'books/D&D 5e/Maps',
      'books/D&D 5e',
      'books',
    ])
  })

  it('libraryPathOf prefixes the collection only for its own folders', () => {
    expect(libraryPathOf('maps', 'Swamps/Bog')).toBe('maps/Swamps/Bog')
    expect(libraryPathOf('maps', 'books/D&D 5e/Maps')).toBe('books/D&D 5e/Maps')
  })

  it('keeps the collection on an own folder named like a shelf', () => {
    const armory = item('Maps/Armory/Keep/hall.png')
    expect(getFolderPath(armory)).toBe('maps/Armory/Keep')
    expect(shelfOf(getFolderPath(armory))).toBeNull()
    expect(getFolderPath(item('maps/Maps/Inner/a.png'))).toBe('maps/Maps/Inner')
    expect(getFolderPath(item('maps/Armoryish/a.png'))).toBe('Armoryish')
    expect(libraryPathOf('maps', 'maps/Armory/Keep')).toBe('maps/Armory/Keep')
    expect(libraryPathOf('maps', 'maps/Maps/Inner')).toBe('maps/Maps/Inner')
  })
})
