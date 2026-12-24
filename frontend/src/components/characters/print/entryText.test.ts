import { describe, it, expect } from 'vitest'
import { printedEntries } from './entryText'
import type { SheetDocument } from '../LayoutRenderer'

const DOCUMENT: SheetDocument = {
  fields: {
    hero: { type: 'text' },
    known: { type: 'content_list', content_type: 'spell', label: 'Spells' },
    signature: { type: 'content_ref', content_type: 'spell', label: 'Signature' },
    kit: { type: 'content_ref', content_type: 'kit' },
    odd: { type: 'content_ref', content_type: 'unknown' },
  },
  content_types: {
    spell: {
      fields: {
        name: { type: 'text', label: 'Name' },
        level: { type: 'number', label: 'Level' },
        school: {
          type: 'select',
          label: 'School',
          options: [{ value: 'evo', label: 'Evocation' }, 'abj'],
        },
        ritual: { type: 'checkbox', label: 'Ritual' },
        lists: { type: 'multiselect', label: 'Lists' },
        table: { type: 'list', label: 'Table' },
        cost: { type: 'text' },
        text: { type: 'textarea', label: 'Description' },
      },
    },
    kit: { label_plural: 'Kits', fields: { text: { type: 'textarea' } } },
  },
}
const ENTRIES = {
  fire: {
    name: 'Fire Bolt',
    level: 0,
    school: 'evo',
    ritual: true,
    lists: ['Wizard', 'Sorcerer'],
    table: [{ a: 1 }],
    cost: '',
    text: 'A bolt.',
  },
  plain: { name: 'Plain', level: 1, school: 'abj', ritual: false, lists: [] },
  mountain: { name: 'Mountain', text: 'Heavy.' },
}

const run = (data: Record<string, unknown>, hidden: string[] = []) =>
  printedEntries(DOCUMENT, data, ENTRIES, new Set(hidden))

describe('printedEntries', () => {
  it('gives each pick with its short properties and its text', () => {
    const [group] = run({ known: [{ _ref: 'fire' }] })
    expect(group.label).toBe('Spells')
    expect(group.entries).toHaveLength(1)
    expect(group.entries[0].name).toBe('Fire Bolt')
    expect(group.entries[0].facts).toEqual([
      { label: 'Level', value: '0' },
      { label: 'School', value: 'Evocation' },
      { label: 'Ritual', value: '✓' },
      { label: 'Lists', value: 'Wizard, Sorcerer' },
    ])
    expect(group.entries[0].texts.map((text) => text.value)).toEqual(['A bolt.'])
  })

  it('includes one the player wrote, and falls back on the type for a label', () => {
    const groups = run({
      known: [{ _inline: true, name: 'Mine', text: 'My own.' }],
      kit: { _ref: 'mountain' },
    })
    expect(groups.map((group) => group.label)).toEqual(['Spells', 'Kits'])
    expect(groups[0].entries[0].texts[0].value).toBe('My own.')
  })

  it('leaves out what adds nothing, is not installed, or is there already', () => {
    expect(
      run({ known: [{ _ref: 'plain' }, { _ref: 'gone' }, null], odd: { _ref: 'fire' } })
    ).toEqual([])
    const groups = run({ known: [{ _ref: 'fire' }, { _ref: 'fire' }], signature: { _ref: 'fire' } })
    expect(groups.map((group) => group.entries.length)).toEqual([1])
  })

  it('leaves out what the sheet is hiding', () => {
    expect(run({ known: [{ _ref: 'fire' }] }, ['known'])).toEqual([])
    expect(printedEntries(null, undefined, {}, new Set())).toEqual([])
  })
})
