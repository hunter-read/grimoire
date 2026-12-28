import { describe, it, expect } from 'vitest'
import { linkField, linkProse, type TextPart } from './entryLinks'

const entry = (type: string, name: string, overrides = {}) => ({
  entry_id: `${type}-${name}`,
  name,
  content_type: type,
  display: '',
  ruleset: false,
  ruleset_name: '',
  origin: 'srd',
  ...overrides,
})

const group = (type: string, label: string, entries: ReturnType<typeof entry>[]) => ({
  content_type: type,
  label,
  label_plural: `${label}s`,
  entries,
})

const GROUPS = [
  group('class', 'Class', [entry('class', 'Druid'), entry('class', 'Fighter')]),
  group('subclass', 'Subclass', [entry('subclass', 'Druid'), entry('subclass', 'Berserker')]),
  group('feature', 'Feature', [
    entry('feature', 'Rage'),
    entry('feature', 'Weapon Mastery (Fighter)'),
    entry('feature', 'Hide, Then Strike'),
    entry('feature', 'Spellcasting', { entry_id: 'one' }),
    entry('feature', 'Spellcasting', { entry_id: 'two' }),
    entry('feature', 'Wild Shape'),
    entry('feature', 'Wild Shape', { ruleset: true, origin: 'ruleset:1' }),
    entry('feature', 'Tides', { ruleset: true, origin: 'ruleset:1' }),
    entry('feature', ''),
  ]),
]

const links = (parts: TextPart[]) =>
  parts.filter((part) => part.entry).map((part) => [part.text, part.entry!.entry_id])
const text = (parts: TextPart[]) => parts.map((part) => part.text).join('')

describe('linkField', () => {
  it('links each name in a list, whatever its case, and changes no text', () => {
    const value = ' druid,Fighter ;  Wizard, 4th level'
    const parts = linkField(value, GROUPS, ['class'])
    expect(links(parts)).toEqual([
      ['druid', 'class-Druid'],
      ['Fighter', 'class-Fighter'],
    ])
    expect(text(parts)).toBe(value)
  })

  it('links a parent and the part of it in brackets', () => {
    expect(links(linkField('Fighter (Berserker)', GROUPS, ['class', 'subclass']))).toEqual([
      ['Fighter', 'class-Fighter'],
      ['Berserker', 'subclass-Berserker'],
    ])
  })

  it('takes the first type a name could be, and none it could not', () => {
    expect(links(linkField('Druid', GROUPS, ['subclass', 'class']))).toEqual([
      ['Druid', 'subclass-Druid'],
    ])
    expect(links(linkField('Rage', GROUPS, ['class']))).toEqual([])
  })

  it('keeps a name that has a separator in it whole', () => {
    expect(
      links(linkField('Weapon Mastery (Fighter), Hide, Then Strike', GROUPS, ['class', 'feature']))
    ).toEqual([
      ['Weapon Mastery (Fighter)', 'feature-Weapon Mastery (Fighter)'],
      ['Hide, Then Strike', 'feature-Hide, Then Strike'],
    ])
  })

  it('never matches part of a longer name', () => {
    expect(links(linkField('Rage Beyond Death, Rager', GROUPS, ['feature']))).toEqual([])
  })

  it('leaves a name two entries share, but not one a ruleset only copies', () => {
    const parts = linkField('Spellcasting, Wild Shape, Tides', GROUPS, ['feature'])
    expect(links(parts).map(([name]) => name)).toEqual(['Wild Shape', 'Tides'])
    expect(parts.find((part) => part.text === 'Wild Shape')!.entry!.origin).toBe('srd')
  })
})

describe('linkProse', () => {
  it('links only a line that says what it lists', () => {
    const value = 'Rage, Druid.\n\nFeatures: Rage (1st), Tides (3rd).\r\nRange: Rage\nClass: Druid.'
    const parts = linkProse(value, GROUPS)
    expect(links(parts)).toEqual([
      ['Rage', 'feature-Rage'],
      ['Tides', 'feature-Tides'],
      ['Druid', 'class-Druid'],
    ])
    expect(text(parts)).toBe(value)
  })
})
