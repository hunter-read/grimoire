import { describe, it, expect } from 'vitest'
import { applySystemSortFilter } from './applySystemSortFilter'
import { FILTER_NONE, FILTER_ANY } from './specialFilters'

const systems = [
  {
    id: 'a',
    name: 'Alpha',
    book_count: 2,
    total_page_count: 100,
    year: 2015,
    is_explicit: false,
    genres: ['Fantasy'],
    system_family: 'd20 System',
    parent_system: 'Dungeons & Dragons',
    edition: '5e',
  },
  {
    id: 'b',
    name: 'Beta',
    book_count: 5,
    total_page_count: 40,
    year: 2020,
    is_explicit: true,
    genres: ['Science Fiction'],
    system_family: 'Fate',
  },
  {
    id: 'c',
    name: 'Gamma',
    book_count: 1,
    total_page_count: 250,
    year: null,
    is_explicit: false,
    genres: [],
    system_family: '',
  },
]

describe('applySystemSortFilter', () => {
  it('sorts by name ascending by default', () => {
    const out = applySystemSortFilter(systems, {})
    expect(out.map((s) => s.id)).toEqual(['a', 'b', 'c'])
  })

  it('sorts by book_count descending', () => {
    const out = applySystemSortFilter(systems, { sort: 'book_count', order: 'desc' })
    expect(out.map((s) => s.id)).toEqual(['b', 'a', 'c'])
  })

  it('sorts by page_count ascending', () => {
    const out = applySystemSortFilter(systems, { sort: 'page_count', order: 'asc' })
    expect(out.map((s) => s.id)).toEqual(['b', 'a', 'c'])
  })

  it('ranks a collection by the books and pages of the systems it holds', () => {
    // Issue #1079: a collection's own shelf is empty, its editions are not.
    const collection = {
      id: 'k',
      name: 'Kappa',
      book_count: 0,
      total_page_count: 0,
      collection_book_count: 9,
      collection_page_count: 900,
    }
    const all = [...systems, collection]
    const byBooks = applySystemSortFilter(all, { sort: 'book_count', order: 'desc' })
    expect(byBooks.map((s) => s.id)).toEqual(['k', 'b', 'a', 'c'])
    const byPages = applySystemSortFilter(all, { sort: 'page_count', order: 'asc' })
    expect(byPages.map((s) => s.id)).toEqual(['b', 'a', 'c', 'k'])
  })

  it('treats missing counts as zero', () => {
    const bare = [{ id: 'x', name: 'X' }, ...systems]
    const out = applySystemSortFilter(bare, { sort: 'book_count', order: 'asc' })
    expect(out[0].id).toBe('x')
    const byPages = applySystemSortFilter(bare, { sort: 'page_count', order: 'asc' })
    expect(byPages[0].id).toBe('x')
  })

  it('sorts null years last', () => {
    const out = applySystemSortFilter(systems, { sort: 'year', order: 'asc' })
    expect(out[out.length - 1].id).toBe('c')
  })

  it('filters by genre', () => {
    const out = applySystemSortFilter(systems, { filters: { genre: 'Fantasy' } })
    expect(out.map((s) => s.id)).toEqual(['a'])
  })

  it('filters by family', () => {
    const out = applySystemSortFilter(systems, { filters: { family: 'Fate' } })
    expect(out.map((s) => s.id)).toEqual(['b'])
  })

  it('filters by parent_system', () => {
    const out = applySystemSortFilter(systems, {
      filters: { parent_system: 'Dungeons & Dragons' },
    })
    expect(out.map((s) => s.id)).toEqual(['a'])
  })

  it('filters by edition', () => {
    const out = applySystemSortFilter(systems, { filters: { edition: '5e' } })
    expect(out.map((s) => s.id)).toEqual(['a'])
  })

  it('filters by explicit', () => {
    const out = applySystemSortFilter(systems, { filters: { explicit: true } })
    expect(out.map((s) => s.id)).toEqual(['b'])
  })

  it('does not mutate the input array', () => {
    const copy = [...systems]
    applySystemSortFilter(systems, { sort: 'book_count', order: 'desc' })
    expect(systems).toEqual(copy)
  })

  describe('special presence filters', () => {
    it('filters to systems with no genre', () => {
      const out = applySystemSortFilter(systems, { filters: { genre: FILTER_NONE } })
      expect(out.map((s) => s.id)).toEqual(['c'])
    })

    it('filters to systems that have any genre', () => {
      const out = applySystemSortFilter(systems, { filters: { genre: FILTER_ANY } })
      expect(out.map((s) => s.id)).toEqual(['a', 'b'])
    })

    it('treats a blank string field as "none"', () => {
      const out = applySystemSortFilter(systems, { filters: { family: FILTER_NONE } })
      expect(out.map((s) => s.id)).toEqual(['c'])
    })

    it('treats a missing field as "none"', () => {
      const out = applySystemSortFilter(systems, { filters: { edition: FILTER_NONE } })
      expect(out.map((s) => s.id)).toEqual(['b', 'c'])
    })

    it('filters to systems with no tags', () => {
      const out = applySystemSortFilter(
        [
          { ...systems[0], tags: ['osr'] },
          { ...systems[1], tags: [] },
        ],
        { filters: { tags: [FILTER_NONE] } }
      )
      expect(out.map((s) => s.id)).toEqual(['b'])
    })

    it('filters to systems that have any tag', () => {
      const out = applySystemSortFilter(
        [
          { ...systems[0], tags: ['osr'] },
          { ...systems[1], tags: [] },
        ],
        { filters: { tags: [FILTER_ANY] } }
      )
      expect(out.map((s) => s.id)).toEqual(['a'])
    })

    // A legacy flat list is read as an AND of single-term groups, so a sentinel
    // mixed with a concrete tag keeps constraining both ways.
    it('still honours a sentinel mixed with a concrete tag', () => {
      const out = applySystemSortFilter(
        [
          { ...systems[0], tags: ['osr'] },
          { ...systems[1], tags: ['grim'] },
        ],
        { filters: { tags: [FILTER_ANY, 'osr'] } }
      )
      expect(out.map((s) => s.id)).toEqual(['a'])
    })

    it('filters to systems with no dice/materials', () => {
      const out = applySystemSortFilter(
        [
          { ...systems[0], dice_materials: ['d20'] },
          { ...systems[1], dice_materials: [] },
        ],
        { filters: { dice: FILTER_NONE } }
      )
      expect(out.map((s) => s.id)).toEqual(['b'])
    })

    // Dice was a multi-select before it was aligned with genre/family, so a
    // preset saved back then still holds an array.
    it('reads a legacy array dice value as its first entry', () => {
      const out = applySystemSortFilter(
        [
          { ...systems[0], dice_materials: ['d20'] },
          { ...systems[1], dice_materials: ['d6'] },
        ],
        { filters: { dice: ['d20'] } }
      )
      expect(out.map((s) => s.id)).toEqual(['a'])
    })
  })

  describe('dice filter', () => {
    it('filters by a single dice/material value', () => {
      const out = applySystemSortFilter(
        [
          { ...systems[0], dice_materials: ['d20', 'cards'] },
          { ...systems[1], dice_materials: ['d6'] },
        ],
        { filters: { dice: 'd20' } }
      )
      expect(out.map((s) => s.id)).toEqual(['a'])
    })
  })

  describe('grouped tag filter', () => {
    const tagged = [
      { ...systems[0], tags: ['building', 'shop'] },
      { ...systems[1], tags: ['building', 'ruined'] },
      { ...systems[2], tags: ['forest'] },
    ]

    it('matches building AND (store OR shop)', () => {
      const out = applySystemSortFilter(tagged, {
        filters: {
          tags: [
            { mode: 'include', tags: ['building'] },
            { mode: 'include', tags: ['store', 'shop'] },
          ],
        },
      })
      expect(out.map((s) => s.id)).toEqual(['a'])
    })

    it('matches building AND NOT ruined', () => {
      const out = applySystemSortFilter(tagged, {
        filters: {
          tags: [
            { mode: 'include', tags: ['building'] },
            { mode: 'exclude', tags: ['ruined'] },
          ],
        },
      })
      expect(out.map((s) => s.id)).toEqual(['a'])
    })
  })
})
