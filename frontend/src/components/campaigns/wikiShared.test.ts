import { describe, it, expect } from 'vitest'
import { defaultCollapsedParents, descendantIds, visLabelKey, visOptions } from './wikiShared'

const page = (id: string, parent_id: string | null = null) => ({ id, parent_id })

// Two top-level pages, each with a run of children, past the auto-collapse
// threshold in total.
const longWiki = () => [
  page('a'),
  page('b'),
  page('a1', 'a'),
  ...Array.from({ length: 12 }, (_, i) => page(`a1-${i}`, 'a1')),
  ...Array.from({ length: 12 }, (_, i) => page(`b-${i}`, 'b')),
]

describe('defaultCollapsedParents', () => {
  it('collapses nothing before pages load or for a short wiki', () => {
    expect(defaultCollapsedParents(null)).toEqual(new Set())
    expect(defaultCollapsedParents([page('a'), page('b'), page('c', 'a')])).toEqual(new Set())
  })

  it('collapses every parent of a long wiki', () => {
    expect(defaultCollapsedParents(longWiki())).toEqual(new Set(['a', 'a1', 'b']))
  })

  it("keeps the open note's ancestors expanded", () => {
    expect(defaultCollapsedParents(longWiki(), 'a1-3')).toEqual(new Set(['b']))
  })

  it('leaves a wiki with a single top-level page open', () => {
    const pages = [page('root'), ...Array.from({ length: 30 }, (_, i) => page(`c${i}`, 'root'))]
    expect(defaultCollapsedParents(pages)).toEqual(new Set())
  })

  it('stops on a parent cycle instead of looping', () => {
    const pages = [...longWiki(), page('x', 'y'), page('y', 'x')]
    const result = defaultCollapsedParents(pages, 'x')
    expect(result.has('a')).toBe(true)
  })
})

describe('descendantIds', () => {
  it('returns the page and everything beneath it', () => {
    const pages = [page('a'), page('b', 'a'), page('c', 'b'), page('d')]
    expect(descendantIds('a', pages)).toEqual(new Set(['a', 'b', 'c']))
  })
})

describe('visibility levels', () => {
  const gms = (n: number) =>
    Array.from({ length: n }, (_, i) => ({ user_id: `gm${i}`, display_name: `GM ${i}` }))
  const soleGm = { viewer_is_gm: true, gms: gms(1) }
  const oneOfTwo = { viewer_is_gm: true, gms: gms(2) }
  const player = { viewer_is_gm: false, gms: gms(1) }

  it('offers "gms" to anyone who has other GMs to share with', () => {
    expect(visOptions(soleGm)).toEqual(['gm', 'group', 'members'])
    expect(visOptions(oneOfTwo)).toEqual(['gm', 'gms', 'group', 'members'])
    expect(visOptions(player)).toEqual(['gm', 'gms', 'group', 'members'])
  })

  it('keeps "gms" on a page that already has it', () => {
    expect(visOptions(soleGm, 'gms')).toContain('gms')
  })

  it('words the author-only level for the viewer', () => {
    expect(visLabelKey('gm', soleGm)).toBe('wiki.vis_gm')
    expect(visLabelKey('gm', oneOfTwo)).toBe('wiki.vis_self')
    expect(visLabelKey('gm', player)).toBe('wiki.vis_self')
  })

  it('names the GMs a page is shared with', () => {
    expect(visLabelKey('gms', oneOfTwo)).toBe('wiki.vis_gms')
    expect(visLabelKey('gms', player)).toBe('wiki.vis_me_and_gm')
    expect(visLabelKey('gms', { ...player, gms: gms(2) })).toBe('wiki.vis_gms')
    expect(visLabelKey('group', player)).toBe('wiki.vis_group')
  })
})
