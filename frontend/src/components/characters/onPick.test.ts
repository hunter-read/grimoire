import { describe, it, expect, vi } from 'vitest'
import { planPick, applyChoice, fieldState, GRANTED_KEY, asList, grantInto } from './onPick'

const SKILLS = ['Arcana', 'History', 'Insight', 'Religion', 'Stealth']

const DOCUMENT = {
  fields: {
    klass: {
      type: 'content_ref',
      content_type: 'class',
      on_pick: [{ choose: 'skills', count: 'skill_choices', from: 'skill_options' }],
    },
    background: {
      type: 'content_ref',
      content_type: 'background',
      on_pick: [
        { grant: 'skills', from: 'skill_proficiencies' },
        { grant: 'feats', ref: 'feat_id', name: 'feat' },
      ],
    },
    species: { type: 'content_ref', content_type: 'species' },
    skills: { type: 'multiselect', options: SKILLS },
    feats: { type: 'content_list', content_type: 'feat' },
  },
}

const ACOLYTE = {
  name: 'Acolyte',
  skill_proficiencies: ['Insight', 'Religion'],
  feat_id: 'magic-initiate',
  feat: 'Magic Initiate (Cleric)',
}
const SAGE = {
  name: 'Sage',
  skill_proficiencies: ['Arcana', 'History'],
  feat_id: 'magic-initiate',
  feat: 'Magic Initiate (Wizard)',
}

// The catalog has the feat, as a feat.
const lookupFound = vi.fn(async (ids: string[]) =>
  Object.fromEntries(ids.map((id) => [id, { content_type: 'feat', source: 'srd', missing: false }]))
)
const lookupMissing = vi.fn(async (ids: string[]) =>
  Object.fromEntries(ids.map((id) => [id, { missing: true }]))
)

describe('planPick — grants', () => {
  it('grants a background its skills', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
      lookup: lookupFound,
    })
    expect(patch.skills).toEqual(['Insight', 'Religion'])
  })

  it('grants the feat as a reference when the catalog has it', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
      lookup: lookupFound,
    })
    expect(patch.feats).toEqual([{ _ref: 'magic-initiate', _source: 'srd' }])
  })

  it('falls back to the name when the catalog does not have it', async () => {
    // Content not loaded into Grimoire still says what the player was given.
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
      lookup: lookupMissing,
    })
    expect(patch.feats).toEqual([{ _inline: true, name: 'Magic Initiate (Cleric)' }])
  })

  it('falls back to the name when there is no catalog to ask', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
    })
    expect(patch.feats).toEqual([{ _inline: true, name: 'Magic Initiate (Cleric)' }])
  })

  it('falls back to the name when the lookup fails', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
      lookup: async () => {
        throw new Error('offline')
      },
    })
    expect((patch.feats as { _inline?: boolean }[])[0]._inline).toBe(true)
  })

  it('does not grant a reference to an entry of another type', async () => {
    // resolve() does not filter by type, and a spell may share a feat's id.
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
      lookup: async () => ({ 'magic-initiate': { content_type: 'spell', missing: false } }),
    })
    expect(patch.feats).toEqual([{ _inline: true, name: 'Magic Initiate (Cleric)' }])
  })

  it('reads comma-separated text as a list', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: { ...ACOLYTE, skill_proficiencies: 'Insight, Religion' },
    })
    expect(patch.skills).toEqual(['Insight', 'Religion'])
  })

  it('skips a granted value the target does not offer', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: { ...ACOLYTE, skill_proficiencies: ['Insight', 'Basket Weaving'] },
    })
    expect(patch.skills).toEqual(['Insight'])
  })

  it('records what it added', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: ACOLYTE,
      lookup: lookupFound,
    })
    expect(patch[GRANTED_KEY]).toEqual({
      background: { skills: ['Insight', 'Religion'], feats: ['magic-initiate'] },
    })
  })

  it('leaves alone a value the player already had', async () => {
    // Not recorded, so changing background later will not take it away.
    const { patch } = await planPick({
      document: DOCUMENT,
      data: { skills: ['Insight'] },
      field: 'background',
      entry: ACOLYTE,
    })
    expect(patch.skills).toEqual(['Insight', 'Religion'])
    expect(
      (patch[GRANTED_KEY] as Record<string, Record<string, string[]>>).background.skills
    ).toEqual(['Religion'])
  })

  it('does nothing for a field with no rules', async () => {
    const { patch, choices } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'species',
      entry: { name: 'Elf' },
    })
    expect(patch).toEqual({})
    expect(choices).toEqual([])
  })

  it('reads a freeform entry the player typed', async () => {
    // Homebrew never loaded into Grimoire works the same way.
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'background',
      entry: { _inline: true, name: 'Hedge Knight', skill_proficiencies: ['Stealth'] },
    })
    expect(patch.skills).toEqual(['Stealth'])
  })
})

describe('planPick — changing your mind', () => {
  const afterAcolyte = {
    background: { _ref: 'acolyte' },
    skills: ['Stealth', 'Insight', 'Religion'],
    feats: [{ _ref: 'magic-initiate' }, { _ref: 'tough' }],
    [GRANTED_KEY]: { background: { skills: ['Insight', 'Religion'], feats: ['magic-initiate'] } },
  }

  it('takes the old pick back off before granting the new one', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: afterAcolyte,
      field: 'background',
      entry: SAGE,
      lookup: lookupFound,
    })
    // Stealth was the player's own and stays; Acolyte's two are gone.
    expect(patch.skills).toEqual(['Stealth', 'Arcana', 'History'])
    // The feat the player chose themselves is untouched.
    expect(patch.feats).toEqual([{ _ref: 'tough' }, { _ref: 'magic-initiate', _source: 'srd' }])
  })

  it('takes everything back when the pick is cleared', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: afterAcolyte,
      field: 'background',
      entry: null,
    })
    expect(patch.skills).toEqual(['Stealth'])
    expect(patch.feats).toEqual([{ _ref: 'tough' }])
    expect(patch[GRANTED_KEY]).toEqual({})
  })

  it('removes a granted freeform entry by name', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {
        feats: [{ _inline: true, name: 'Magic Initiate (Cleric)' }],
        [GRANTED_KEY]: { background: { feats: ['Magic Initiate (Cleric)'] } },
      },
      field: 'background',
      entry: null,
    })
    expect(patch.feats).toEqual([])
  })

  it('leaves a row added by hand that differs from the grant only in case', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {
        feats: [{ _inline: true, name: 'Lucky' }, { _ref: 'lucky' }],
        [GRANTED_KEY]: { background: { feats: ['Lucky'] } },
      },
      field: 'background',
      entry: null,
    })
    expect(patch.feats).toEqual([{ _ref: 'lucky' }])
  })

  it('copes with a grant the player already removed by hand', async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: { ...afterAcolyte, skills: ['Stealth'] },
      field: 'background',
      entry: null,
    })
    expect(patch.skills).toEqual(['Stealth'])
  })

  it("keeps other picks' grants", async () => {
    const { patch } = await planPick({
      document: DOCUMENT,
      data: {
        ...afterAcolyte,
        [GRANTED_KEY]: { ...afterAcolyte[GRANTED_KEY], klass: { skills: ['Stealth'] } },
      },
      field: 'background',
      entry: null,
    })
    expect(patch[GRANTED_KEY]).toEqual({ klass: { skills: ['Stealth'] } })
  })
})

describe('planPick — prompts', () => {
  it('names the prompts a pick opens, alongside its grants', async () => {
    const document = {
      ...DOCUMENT,
      fields: {
        ...DOCUMENT.fields,
        klass: { ...DOCUMENT.fields.klass, on_pick: [{ prompt: 'class_skills' }] },
      },
    }
    const plan = await planPick({ document, data: {}, field: 'klass', entry: { name: 'Wizard' } })
    expect(plan.prompts).toEqual(['class_skills'])
    expect(plan.choices).toEqual([])
  })

  it('opens nothing when the pick is cleared', async () => {
    const document = {
      ...DOCUMENT,
      fields: {
        ...DOCUMENT.fields,
        klass: { ...DOCUMENT.fields.klass, on_pick: [{ prompt: 'class_skills' }] },
      },
    }
    const plan = await planPick({ document, data: {}, field: 'klass', entry: null })
    expect(plan.prompts).toEqual([])
  })
})

describe('planPick — choices', () => {
  const WIZARD = { name: 'Wizard', skill_choices: 2, skill_options: ['Arcana', 'History'] }

  it('asks for a choice rather than deciding', async () => {
    const { patch, choices } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'klass',
      entry: WIZARD,
    })
    expect(choices).toEqual([
      { source: 'klass', target: 'skills', count: 2, options: ['Arcana', 'History'], label: '' },
    ])
    expect(patch.skills).toBeUndefined()
  })

  it('takes a fixed count as well as one read from the entry', async () => {
    const document = {
      ...DOCUMENT,
      fields: {
        ...DOCUMENT.fields,
        klass: {
          ...DOCUMENT.fields.klass,
          on_pick: [{ choose: 'skills', count: 1, from: 'skill_options', label: 'Pick one' }],
        },
      },
    }
    const { choices } = await planPick({ document, data: {}, field: 'klass', entry: WIZARD })
    expect(choices[0].count).toBe(1)
    expect(choices[0].label).toBe('Pick one')
  })

  it('asks nothing when there is nothing to choose from', async () => {
    const { choices } = await planPick({
      document: DOCUMENT,
      data: {},
      field: 'klass',
      entry: { ...WIZARD, skill_options: [] },
    })
    expect(choices).toEqual([])
  })

  it('records a choice under the pick that asked for it', () => {
    const patch = applyChoice({
      data: { skills: ['Stealth'] },
      choice: { source: 'klass', target: 'skills' },
      picked: ['Arcana', 'Stealth'],
    })
    // Stealth was already there, so it is not re-added or recorded.
    expect(patch.skills).toEqual(['Stealth', 'Arcana'])
    expect(patch[GRANTED_KEY]).toEqual({ klass: { skills: ['Arcana'] } })
  })

  it('so re-picking the class takes the chosen skills back off', async () => {
    const chosen = applyChoice({
      data: {},
      choice: { source: 'klass', target: 'skills' },
      picked: ['Arcana'],
    })
    const { patch } = await planPick({
      document: DOCUMENT,
      data: { klass: { _ref: 'wizard' }, ...chosen },
      field: 'klass',
      entry: null,
    })
    expect(patch.skills).toEqual([])
  })
})

describe('fieldState', () => {
  const derived = { type: 'number', default_from: "ref(species, 'speed')" }

  it('shows the derived value until the player sets one', () => {
    expect(fieldState('speed', derived, {}, { speed: 25 })).toEqual({
      value: 25,
      derived: true,
      overridden: false,
    })
  })

  it("shows the player's value once they set it", () => {
    expect(fieldState('speed', derived, { speed: 40 }, { speed: 40 })).toEqual({
      value: 40,
      derived: false,
      overridden: true,
    })
  })

  it('treats a plain field as neither', () => {
    expect(fieldState('hp', { type: 'number' }, { hp: 7 }, {})).toEqual({
      value: 7,
      derived: false,
      overridden: false,
    })
  })
})

describe('planPick — several entries at once', () => {
  const DOC = {
    fields: {
      species: {
        type: 'content_ref',
        content_type: 'species',
        on_pick: [
          { grant: 'traits', from: 'trait_ids', names: 'traits', carry: { species: 'name' } },
        ],
      },
      traits: { type: 'content_list', content_type: 'trait' },
    },
  }
  const DWARF = {
    name: 'Dwarf',
    trait_ids: 'dwarf-darkvision, dwarf-stonecunning',
    traits: 'Darkvision, Stonecunning',
  }

  it('grants each as a reference when the catalog has it', async () => {
    const { patch } = await planPick({
      document: DOC,
      data: {},
      field: 'species',
      entry: DWARF,
      lookup: async (ids) =>
        Object.fromEntries(
          ids.map((id) => [id, { content_type: 'trait', source: 'srd', missing: false }])
        ),
    })
    expect(patch.traits).toEqual([
      { _ref: 'dwarf-darkvision', _source: 'srd' },
      { _ref: 'dwarf-stonecunning', _source: 'srd' },
    ])
  })

  it('falls back to each name, carrying the source, without the catalog', async () => {
    // Without content installed the player still sees what the species gives,
    // and where it came from.
    const { patch } = await planPick({ document: DOC, data: {}, field: 'species', entry: DWARF })
    expect(patch.traits).toEqual([
      { _inline: true, species: 'Dwarf', name: 'Darkvision' },
      { _inline: true, species: 'Dwarf', name: 'Stonecunning' },
    ])
  })

  it('takes them all back when the species changes', async () => {
    const first = await planPick({ document: DOC, data: {}, field: 'species', entry: DWARF })
    const { patch } = await planPick({
      document: DOC,
      data: { ...first.patch },
      field: 'species',
      entry: null,
    })
    expect(patch.traits).toEqual([])
  })
})

describe('asList', () => {
  it('splits text on its commas, and takes a list item for item', () => {
    expect(asList('a, b,,c')).toEqual(['a', 'b', 'c'])
    expect(asList(['Fighting Style, Defense', 'Second Wind'])).toEqual([
      'Fighting Style, Defense',
      'Second Wind',
    ])
  })

  it("reads a list's rows by their _ref, or by their name", () => {
    const rows = [{ _ref: 'alert', name: 'Alert' }, { _inline: true, name: 'Lucky' }, 'tough']
    expect(asList(rows)).toEqual(['alert', '', 'tough'])
    expect(asList(rows, 'name')).toEqual(['Alert', 'Lucky', 'tough'])
  })

  it('reads one object as a list of one, and nothing else as a list', () => {
    expect(asList({ _ref: 'alert', name: 'Alert' })).toEqual(['alert'])
    expect(asList({ _ref: 'alert', name: 'Alert' }, 'name')).toEqual(['Alert'])
    expect(asList({ name: 'Alert' })).toEqual([])
    // A formula reads a missing property as 0: no entry "0".
    expect(asList(0)).toEqual([])
    expect(asList(null)).toEqual([])
  })

  it('keeps the empty slots of text paired by position', () => {
    expect(asList('A,,C', 'name', { slots: true })).toEqual(['A', '', 'C'])
    expect(asList(' , ', 'name', { slots: true })).toEqual([])
  })
})

describe('grantInto', () => {
  it('takes any value into a multiselect with no options, as add does', () => {
    const added: string[] = []
    const list = grantInto({
      definition: { type: 'multiselect' },
      list: ['Common'],
      pairs: [
        ['Elvish', ''],
        ['Common', ''],
        ['', ''],
      ],
      record: (key) => added.push(key),
    })
    expect(list).toEqual(['Common', 'Elvish'])
    expect(added).toEqual(['Elvish'])
  })
})

describe('grantInto a content_list with per-entry defaults', () => {
  const definition = {
    type: 'content_list',
    content_type: 'feature',
    per_entry_fields: {
      uses: { type: 'number', default_from: 'row.uses + bonus' },
      ready: { type: 'checkbox', default: true },
    },
  }
  const resolved = {
    surge: { content_type: 'feature', source: 'srd', missing: false, data: { uses: 1 } },
  }

  it('starts each row it adds against the sheet, the entry read as row', () => {
    const list = grantInto({
      definition,
      list: [],
      pairs: [
        ['surge', 'Action Surge'],
        ['', 'Second Wind'],
      ],
      carried: { uses: 2 },
      resolved,
      record: () => {},
      sheet: { bonus: 1 },
    })
    expect(list).toEqual([
      { _ref: 'surge', _source: 'srd', _per: { uses: 2, ready: true } },
      { _inline: true, uses: 2, name: 'Second Wind', _per: { uses: 3, ready: true } },
    ])
  })

  it('still starts each row without a sheet, reading the row alone', () => {
    const list = grantInto({
      definition,
      list: [],
      pairs: [['surge', 'Action Surge']],
      resolved,
      record: () => {},
    })
    // `bonus` is unknown there and reads as 0.
    expect(list).toEqual([{ _ref: 'surge', _source: 'srd', _per: { uses: 1, ready: true } }])
  })

  it('reaches a pick’s grants through planPick', async () => {
    const { patch } = await planPick({
      document: {
        fields: {
          klass: {
            type: 'content_ref',
            on_pick: [{ grant: 'features', from: 'features' }],
          },
          features: definition,
        },
      },
      data: {},
      field: 'klass',
      entry: { features: ['surge'] },
      lookup: async () => resolved,
      sheet: () => ({ bonus: 2 }),
    })
    expect(patch.features).toEqual([
      { _ref: 'surge', _source: 'srd', _per: { uses: 3, ready: true } },
    ])
  })
})
