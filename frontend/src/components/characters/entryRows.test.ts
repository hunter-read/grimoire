import { describe, it, expect, vi } from 'vitest'
import { entryOf, entryRow, perEntryState, startEntryRow, withRowComputed } from './entryRows'
import type { EntryListDefinition } from './entryRows'

const ENTRIES = {
  flame: { name: 'Flame Tongue', attunement: true, attack_bonus: 0 },
  dagger: { name: 'Dagger +1', attunement: false, attack_bonus: 1 },
}

const LIST: EntryListDefinition = {
  type: 'content_list',
  per_entry_fields: {
    attuned: { type: 'checkbox' },
    equipped: { type: 'checkbox' },
  },
}

const SHEET = { proficiency: 3, _entries: ENTRIES }

describe('entryOf', () => {
  it('looks a reference up, and a freeform entry is its own', () => {
    expect(entryOf({ _ref: 'flame' }, ENTRIES)).toBe(ENTRIES.flame)
    const inline = { _inline: true, name: 'Mine' }
    expect(entryOf(inline, ENTRIES)).toBe(inline)
  })

  it('is undefined for an entry not to hand, or something that is not a row', () => {
    expect(entryOf({ _ref: 'wish' }, ENTRIES)).toBeUndefined()
    expect(entryOf({ _ref: 'flame' }, null)).toBeUndefined()
    expect(entryOf(null, ENTRIES)).toBeUndefined()
    expect(entryOf(['flame'], ENTRIES)).toBeUndefined()
  })
})

describe('entryRow', () => {
  it('reads the entry with the per-entry values on top, and its id', () => {
    const row = entryRow(LIST, { _ref: 'flame', _per: { attuned: true } }, SHEET)
    expect(row).toEqual({
      name: 'Flame Tongue',
      attunement: true,
      attack_bonus: 0,
      attuned: true,
      _ref: 'flame',
    })
  })

  it('reads a freeform entry as written, its flag included', () => {
    const row = entryRow(LIST, { _inline: true, name: 'Lucky Coin', _per: { equipped: true } }, {})
    expect(row).toMatchObject({ _inline: true, name: 'Lucky Coin', equipped: true })
    expect(row).not.toHaveProperty('_ref')
  })

  it('reads an entry not to hand as its own values and id alone', () => {
    expect(entryRow(LIST, { _ref: 'wish', _per: { attuned: true } }, SHEET)).toEqual({
      attuned: true,
      _ref: 'wish',
    })
  })

  it('takes the entries it is given over the sheet’s', () => {
    const row = entryRow(LIST, { _ref: 'wish' }, SHEET, { wish: { name: 'Wish' } })
    expect(row).toEqual({ name: 'Wish', _ref: 'wish' })
  })

  it('is null for something that is not a row', () => {
    expect(entryRow(LIST, null, SHEET)).toBeNull()
    expect(entryRow(LIST, 'flame', SHEET)).toBeNull()
  })

  it('works the row_computed values out in order, beside the sheet', () => {
    const definition = {
      ...LIST,
      row_computed: {
        to_hit: 'proficiency + row.attack_bonus',
        loud: { formula: 'row.to_hit > 3' },
        broken: 'row.attack_bonus +',
        odd: { label: 'not a formula' },
      },
    }
    const row = entryRow(definition, { _ref: 'dagger' }, SHEET)!
    expect(row.to_hit).toBe(4)
    expect(row.loud).toBe(true)
    expect(row.broken).toBeNull()
    expect(row.odd).toBeNull()
  })
})

describe('withRowComputed', () => {
  it('leaves a row alone when the list works nothing out', () => {
    const row = { name: 'x' }
    expect(withRowComputed(LIST, row, {})).toBe(row)
    expect(withRowComputed({ row_computed: ['nope'] }, row, {})).toBe(row)
  })
})

describe('perEntryState', () => {
  const field = {
    type: 'checkbox',
    visible_if: 'row.attunement',
    disabled_if: 'not row.attuned && count_refs(items, "attuned") >= 1',
  }
  const sheet = { items: [{ _ref: 'flame', _per: { attuned: true } }], _entries: ENTRIES }

  it('shows a field only where visible_if holds', () => {
    expect(perEntryState(field, { attunement: true }, sheet).shown).toBe(true)
    expect(perEntryState(field, { attunement: false }, sheet).shown).toBe(false)
  })

  it('locks a field where disabled_if holds, reading the sheet beside the row', () => {
    expect(perEntryState(field, { attunement: true, attuned: false }, sheet).locked).toBe(true)
    expect(perEntryState(field, { attunement: true, attuned: true }, sheet).locked).toBe(false)
  })

  it('shows and unlocks a field whose condition is broken, or that has none', () => {
    const broken = { visible_if: 'row.(', disabled_if: 'row.(' }
    expect(perEntryState(broken, {}, {})).toEqual({ shown: true, locked: false })
    expect(perEntryState({ type: 'checkbox' }, null, {})).toEqual({ shown: true, locked: false })
    expect(perEntryState(undefined, null, {})).toEqual({ shown: true, locked: false })
  })
})

describe('startEntryRow', () => {
  const definition: EntryListDefinition = {
    type: 'content_list',
    per_entry_fields: {
      qty: { type: 'number', default: 1 },
      attuned: { type: 'checkbox', default_from: 'row.attunement && proficiency > 2' },
      to_hit: { type: 'number', default_from: 'proficiency + row.attack_bonus', default: 0 },
      note: { type: 'text', default_from: 'row.name' },
      ammo: { type: 'content_ref', default_from: 'row.ammo_id' },
      broken: { type: 'number', default_from: 'row.(', default: 7 },
      empty: { type: 'text', default_from: "''" },
    },
  }

  it('starts each field from its default, then its default_from on the added entry', () => {
    const entry = { name: 'Longbow', attunement: true, attack_bonus: 2, ammo_id: 'arrow' }
    const row = startEntryRow(definition, { _ref: 'bow', _source: 'srd' }, entry, SHEET)
    expect(row).toEqual({
      _ref: 'bow',
      _source: 'srd',
      _per: {
        qty: 1,
        attuned: true,
        to_hit: 5,
        note: 'Longbow',
        ammo: { _ref: 'arrow' },
        broken: 7,
      },
    })
  })

  it('keeps what the row already sets', () => {
    const row = startEntryRow(
      definition,
      { _ref: 'dagger', _per: { qty: 4, to_hit: 0 } },
      ENTRIES.dagger,
      SHEET
    )
    expect(row._per).toMatchObject({ qty: 4, to_hit: 0, note: 'Dagger +1' })
  })

  it('reads a freeform entry as the row itself', () => {
    const row = startEntryRow(definition, { _inline: true, name: 'Odd Stone' }, null, SHEET)
    expect(row._per).toMatchObject({ qty: 1, note: 'Odd Stone', to_hit: 3 })
  })

  it('reads the sheet’s entries when not given one', () => {
    const row = startEntryRow(definition, { _ref: 'dagger' }, null, SHEET)
    expect(row._per).toMatchObject({ to_hit: 4, note: 'Dagger +1' })
  })

  it('works the sheet out only when a default_from needs it', () => {
    const sheet = vi.fn(() => SHEET)
    const plain = { per_entry_fields: { qty: { type: 'number', default: 1 } } }
    expect(startEntryRow(plain, { _ref: 'dagger' }, null, sheet)).toEqual({
      _ref: 'dagger',
      _per: { qty: 1 },
    })
    expect(sheet).not.toHaveBeenCalled()
    startEntryRow(definition, { _ref: 'dagger' }, null, sheet)
    expect(sheet).toHaveBeenCalledTimes(1)
  })

  it('leaves a row alone when there is nothing to start', () => {
    const item = { _ref: 'dagger' }
    expect(startEntryRow(LIST, item, null, SHEET)).toBe(item)
    expect(startEntryRow(undefined, item, null, SHEET)).toBe(item)
  })

  it('stores each result as its field does', () => {
    const typed: EntryListDefinition = {
      per_entry_fields: {
        n: { type: 'number', default_from: "'abc'" },
        b: { type: 'checkbox', default_from: '1' },
        t: { type: 'text', default_from: '3' },
        list: { type: 'multiselect', default_from: 'row.tags' },
        blank_ref: { type: 'content_ref', default_from: "'  '" },
        object_ref: { type: 'content_ref', default_from: 'row.picked' },
        bad_ref: { type: 'content_ref', default_from: 'row.tags' },
        refless: { type: 'content_ref', default_from: 'row.no_ref' },
      },
    }
    const entry = {
      tags: ['a'],
      picked: { _ref: 'arrow', _source: 'srd', name: 'Arrow', weight: 1 },
      no_ref: { name: 'x' },
    }
    const row = startEntryRow(typed, { _ref: 'x' }, entry, {})
    expect(row._per).toEqual({
      b: true,
      t: '3',
      object_ref: { _ref: 'arrow', _source: 'srd' },
    })
    const unsourced = { picked: { _ref: 'arrow' } }
    expect(startEntryRow(typed, { _ref: 'x' }, unsourced, {})._per).toMatchObject({
      object_ref: { _ref: 'arrow' },
    })
  })
})
