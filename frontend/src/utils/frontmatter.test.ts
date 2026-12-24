import { describe, it, expect } from 'vitest'
import { splitFrontmatter } from './frontmatter'

describe('splitFrontmatter', () => {
  it('splits a leading YAML block from the body', () => {
    expect(splitFrontmatter('---\ntitle: Spells\nlevel: 3\n---\n\n# Fireball')).toEqual({
      frontmatter: 'title: Spells\nlevel: 3',
      body: '\n# Fireball',
    })
  })

  it('takes lists, nested values and keys with spaces', () => {
    const yaml = 'tags:\n- spell\n- fire\nCasting time: 1 action\nsource:\n  book: PHB'
    expect(splitFrontmatter(`---\n${yaml}\n---\nBody`)).toEqual({ frontmatter: yaml, body: 'Body' })
  })

  it('takes a file that is only frontmatter', () => {
    expect(splitFrontmatter('---\ntitle: Spells\n---')).toEqual({
      frontmatter: 'title: Spells',
      body: '',
    })
  })

  it.each([
    ['no block', '# Fireball'],
    ['a horizontal rule', '---\n\nSome text\n\n---\nMore'],
    ['prose between two rules', '---\nSource: PHB\n\n# Fireball\n\nBoom.\n\n---\nMore'],
    ['a block that never closes', '---\ntitle: Spells\n\n# Fireball'],
    ['a block further down', '# Fireball\n\n---\ntitle: Spells\n---'],
  ])('leaves %s alone', (_name, text) => {
    expect(splitFrontmatter(text)).toEqual({ frontmatter: null, body: text })
  })
})
