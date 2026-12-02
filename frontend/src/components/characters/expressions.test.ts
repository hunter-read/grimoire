import { describe, it, expect } from 'vitest'
import {
  evaluate,
  parse,
  computeValues,
  runValidators,
  visibleFields,
  isVisible,
  ExpressionError,
  computedOverrides,
  MAX_EACH_ROWS,
} from './expressions'

// These mirror backend/tests/test_character_engine.py::TestExpressions. The two
// evaluators must agree, so the cases are deliberately the same ones.

describe('expressions', () => {
  describe('arithmetic and functions', () => {
    it.each([
      ['1 + 2', 3],
      ['10 - 4 * 2', 2],
      ['(10 - 4) * 2', 12],
      ['7 / 2', 3.5],
      ['8 / 2', 4],
      ['7 % 3', 1],
      ['-5 + 2', -3],
      ['floor(3.7)', 3],
      ['ceil(3.2)', 4],
      ['abs(-4)', 4],
      ['min(3, 1, 2)', 1],
      ['max(3, 1, 2)', 3],
      ['clamp(15, 1, 10)', 10],
      ['sum(1, 2, 3)', 6],
      ['signed(3)', '+3'],
      ['signed(-2)', '-2'],
      ['signed(0)', '+0'],
    ])('%s evaluates to %s', (formula, expected) => {
      expect(evaluate(formula, {})).toBe(expected)
    })
  })

  describe('logic', () => {
    it.each([
      ['2 > 1', true],
      ['1 >= 1', true],
      ['2 == 2', true],
      ['2 != 3', true],
      ['1 > 2 or 2 > 1', true],
      ['1 > 2 and 2 > 1', false],
      ['not (1 > 2)', true],
      ["2 > 1 ? 'yes' : 'no'", 'yes'],
      ["1 > 2 ? 'yes' : 'no'", 'no'],
      ['if(2 > 1, 10, 20)', 10],
    ])('%s evaluates to %s', (formula, expected) => {
      expect(evaluate(formula, {})).toBe(expected)
    })
  })

  it('reads values from the context', () => {
    expect(evaluate('floor((strength - 10) / 2)', { strength: 16 })).toBe(3)
    expect(evaluate('floor((strength - 10) / 2)', { strength: 8 })).toBe(-1)
  })

  it('reads dotted paths out of nested objects', () => {
    expect(evaluate('a.b.c', { a: { b: { c: 42 } } })).toBe(42)
  })

  it('compares strings case-insensitively', () => {
    expect(evaluate("race == 'Elf'", { race: 'elf' })).toBe(true)
  })

  describe('half-filled sheets still render', () => {
    it.each([
      ['missing + 1', {}],
      ['strength / 0', { strength: 10 }],
      ['strength % 0', { strength: 10 }],
      ['level + 1', { level: '' }],
      ['level + 1', { level: 'not a number' }],
    ])('%s does not throw', (formula, context) => {
      expect(() => evaluate(formula, context)).not.toThrow()
    })

    it('treats division by zero as zero', () => {
      expect(evaluate('10 / 0', {})).toBe(0)
    })

    it('returns the fallback for an unparseable formula', () => {
      expect(evaluate('1 +', {}, -1)).toBe(-1)
    })
  })

  describe('the sandbox', () => {
    it.each(["__import__('os')", 'eval("1+1")', 'globals()', 'alert(1)'])(
      'rejects %s',
      (formula) => {
        expect(() => parse(formula)).toThrow(ExpressionError)
      }
    )

    it('cannot reach JavaScript internals through a dotted path', () => {
      // A name like `window.location` or `x.constructor` is a *path*, so it
      // parses like any other. What makes it harmless is evaluation: a path
      // only reads own properties of plain objects, so it resolves to 0 rather
      // than reaching a global or a prototype.
      expect(evaluate('strength.constructor', { strength: 16 })).toBe(0)
      expect(evaluate('a.__proto__', { a: {} })).toBe(0)
      expect(evaluate('a.toString', { a: {} })).toBe(0)
      expect(evaluate('window.location', {})).toBe(0)
      expect(evaluate('this.constructor', {})).toBe(0)
    })
  })
})

describe('computeValues', () => {
  const document = {
    fields: { strength: { type: 'number', default: 10 } },
    computed: { str_mod: { formula: 'floor((strength - 10) / 2)' } },
  }

  it('computes from data', () => {
    expect(computeValues(document, { strength: 16 })).toEqual({ str_mod: 3 })
  })

  it('falls back to declared defaults', () => {
    expect(computeValues(document, {})).toEqual({ str_mod: 0 })
  })

  it('resolves chained dependencies regardless of declaration order', () => {
    const chained = {
      fields: { strength: { type: 'number', default: 0 } },
      computed: {
        total: { formula: 'doubled + 1' },
        doubled: { formula: 'strength * 2' },
      },
    }
    expect(computeValues(chained, { strength: 5 })).toEqual({ doubled: 10, total: 11 })
  })

  it('terminates on a cyclic schema', () => {
    const cyclic = {
      fields: {},
      computed: { a: { formula: 'b + 1' }, b: { formula: 'a + 1' } },
    }
    expect(() => computeValues(cyclic, {})).not.toThrow()
  })

  it('returns an empty object when there is nothing computed', () => {
    expect(computeValues({ fields: {} }, {})).toEqual({})
  })
})

// --- Phase 2: list functions, validators, visibility ------------------------
// These mirror backend/tests/test_character_engine.py's Phase 2 classes. The
// two evaluators must agree, so the cases are deliberately the same.

describe('list functions', () => {
  const rows = [
    { name: 'Sword', qty: 1, equipped: true },
    { name: 'Rope', qty: 2, equipped: false },
    { name: 'Torch', qty: 5, equipped: true },
  ]
  const context = { kit: rows, langs: ['common', 'elvish'] }

  it.each([
    ["count_where(kit, 'equipped')", 2],
    ["count_where(kit, 'equipped', false)", 1],
    ["sum_where(kit, 'qty')", 8],
    ["sum_where(kit, 'qty', 'equipped', true)", 6],
    ["any_where(kit, 'equipped')", true],
    ["sum(column(kit, 'qty'))", 8],
    ["max(column(kit, 'qty'))", 5],
    ["min(column(kit, 'qty'))", 1],
    ['len(kit)', 3],
  ])('%s evaluates to %s', (formula, expected) => {
    expect(evaluate(formula, context)).toBe(expected)
  })

  it('contains matches a multiselect case-insensitively', () => {
    expect(evaluate("contains(langs, 'Elvish')", context)).toBe(true)
    expect(evaluate("contains(langs, 'orcish')", context)).toBe(false)
  })

  it('tolerates a field that is not a list', () => {
    expect(evaluate("count_where(kit, 'equipped')", { kit: 'nonsense' })).toBe(0)
  })

  it('ignores rows that are not objects', () => {
    expect(evaluate("count_where(kit, 'a')", { kit: ['x', 5, null] })).toBe(0)
  })
})

describe('runValidators', () => {
  const document = {
    fields: {
      level: { type: 'number', default: 1 },
      equipment: { type: 'list', columns: [{ key: 'equipped', type: 'checkbox' }] },
    },
    computed: { carried: { formula: "count_where(equipment, 'equipped')" } },
    validators: [
      { rule: 'level >= 3', severity: 'error', message: 'Too low' },
      { rule: 'carried <= 2', severity: 'warning', message: 'Overloaded' },
    ],
  }

  it('reports only the rules that failed', () => {
    const fired = runValidators(document, { level: 5, equipment: [{ equipped: true }] })
    expect(fired).toEqual([])
  })

  it('reports a failing rule with its message and severity', () => {
    const fired = runValidators(document, { level: 1, equipment: [] })
    expect(fired).toHaveLength(1)
    expect(fired[0]).toMatchObject({ message: 'Too low', severity: 'error' })
  })

  it('evaluates rules against computed values too', () => {
    const fired = runValidators(document, {
      level: 5,
      equipment: [{ equipped: true }, { equipped: true }, { equipped: true }],
    })
    expect(fired).toHaveLength(1)
    expect(fired[0].message).toBe('Overloaded')
  })

  it('defaults an unrecognised severity to warning', () => {
    const doc = { fields: {}, validators: [{ rule: '1 == 2', severity: 'nonsense', message: 'x' }] }
    expect(runValidators(doc, {})[0].severity).toBe('warning')
  })

  it('stays quiet about a rule it cannot evaluate', () => {
    // Schema validation rejects these at install, so reaching here means a
    // stored document drifted — inventing a warning would be worse.
    const doc = { fields: {}, validators: [{ rule: '1 +', message: 'broken' }] }
    expect(runValidators(doc, {})).toEqual([])
  })

  it('returns nothing when the schema declares no validators', () => {
    expect(runValidators({ fields: {} }, {})).toEqual([])
  })
})

describe('visibleFields', () => {
  const document = {
    fields: {
      is_caster: { type: 'checkbox' },
      spell_dc: { type: 'number', visible_if: 'is_caster' },
      level: { type: 'number', default: 1 },
      capstone: { type: 'text', visible_if: 'level >= 20' },
    },
    computed: {},
  }

  it('reports only fields that declare a condition', () => {
    expect(Object.keys(visibleFields(document, {})).sort()).toEqual(['capstone', 'spell_dc'])
  })

  it('reflects the current values', () => {
    expect(visibleFields(document, { is_caster: true, level: 20 })).toEqual({
      spell_dc: true,
      capstone: true,
    })
    expect(visibleFields(document, { is_caster: false, level: 3 })).toEqual({
      spell_dc: false,
      capstone: false,
    })
  })

  it('shows a field whose condition is broken rather than hiding it', () => {
    // Losing access to your own data is the worse failure.
    const broken = { fields: { x: { type: 'text', visible_if: '1 +' } } }
    expect(visibleFields(broken, {})).toEqual({ x: true })
  })
})

describe('isVisible', () => {
  it('treats an absent condition as visible', () => {
    expect(isVisible(undefined, {})).toBe(true)
    expect(isVisible('', {})).toBe(true)
  })

  it('evaluates a condition against the context', () => {
    expect(isVisible('level > 4', { level: 5 })).toBe(true)
    expect(isVisible('level > 4', { level: 2 })).toBe(false)
  })
})

// --- Phase 3: catalog references -------------------------------------------
// Mirrors backend/tests/test_content_catalog.py and the engine's catalog tests.
// A reference is {_ref, _source, _per}; reading an entry's own properties needs
// the resolved table, which rides in the context as `_entries`.

describe('catalog functions', () => {
  const entries = {
    fireball: { name: 'Fireball', level: 3, school: 'evocation' },
    shield: { name: 'Shield', level: 1, school: 'abjuration' },
  }
  const context = {
    spells: [
      { _ref: 'fireball', _per: { prepared: true } },
      { _ref: 'shield' },
      { _inline: true, name: 'My Cantrip' },
    ],
    klass: { _ref: 'fireball' },
    _entries: entries,
  }

  it.each([
    ["ref(klass, 'name')", 'Fireball'],
    ["ref(klass, 'level')", 3],
    ["sum_refs(spells, 'level')", 4],
    ["has_ref(spells, 'fireball')", true],
    ["has_ref(spells, 'missing')", false],
    ['count_refs(spells)', 3],
    ["count_refs(spells, 'prepared')", 1],
    ["count_refs(spells, 'level', 3)", 1],
  ])('%s evaluates to %s', (formula, expected) => {
    expect(evaluate(formula, context)).toBe(expected)
  })

  it('layers the character’s per-entry notes over the catalog entry', () => {
    // `prepared` lives on the character, `level` on the entry; both resolve.
    expect(evaluate("count_refs(spells, 'prepared')", context)).toBe(1)
  })

  it('reads empty before the catalog has resolved', () => {
    // A sheet renders before its entries arrive; it must not throw. Empty
    // rather than 0, so `ref(klass, 'x') != ''` is false for an unpicked one.
    expect(evaluate("ref(klass, 'name')", { klass: { _ref: 'fireball' } })).toBe('')
    expect(evaluate("sum_refs(spells, 'level')", { spells: context.spells })).toBe(0)
  })

  it('counts an inline entry but cannot read catalog properties from it', () => {
    expect(evaluate('count_refs(spells)', context)).toBe(3)
    expect(evaluate("sum_refs(spells, 'level')", context)).toBe(4)
  })

  it('tolerates a reference field that is not a list', () => {
    expect(evaluate("sum_refs(klass, 'level')", context)).toBe(3)
    expect(evaluate('count_refs(nothing)', context)).toBe(0)
  })
  it('reads a freeform entry’s own per-entry notes', () => {
    const withNotes = {
      ...context,
      spells: [...context.spells, { _inline: true, name: 'Homebrew', _per: { prepared: true } }],
    }
    expect(evaluate("count_refs(spells, 'prepared')", withNotes)).toBe(2)
  })
})

describe('sum_qty', () => {
  it.each([
    // 2 x 3 + 1 x 5 + a blank quantity counting once: 4.
    ["sum_qty(kit, 'mass')", 15],
    // A quantity column of another name; the row without one counts once.
    ["sum_qty(kit, 'mass', 'count')", 16],
    ["sum_qty(nothing, 'mass')", 0],
  ])('%s evaluates to %s', (formula, expected) => {
    const kit = [
      { mass: 3, qty: 2, count: 1 },
      { mass: 5, qty: 1, count: 0 },
      { mass: 4, qty: '', count: 1.5 },
      { mass: 7, qty: 0 },
    ]
    expect(evaluate(formula, { kit })).toBe(expected)
  })

  it('reads picked entries with the character’s quantity on top', () => {
    const context = {
      gear: [
        { _ref: 'rope', _per: { qty: 2 } },
        { _ref: 'torch' },
        { _inline: true, name: 'Idol', weight: 3, _per: { qty: 2 } },
      ],
      _entries: { rope: { weight: 5 }, torch: { weight: 1 } },
    }
    expect(evaluate("sum_qty(gear, 'weight')", context)).toBe(17)
  })
})

describe('at', () => {
  // Mirrors the backend's TestAt cases: the two evaluators must agree.
  const context = {
    levels: [
      { class: 'wizard', die: 6 },
      { class: 'wizard', die: 4 },
      { class: 'fighter', die: 10 },
    ],
    classes: [
      { _ref: 'wizard', _per: { subclass: 'evoker' } },
      { _inline: true, name: 'Homebrew', hit_die: 8 },
      { _ref: 'not-installed' },
    ],
    langs: ['Elvish', 'Dwarvish'],
    _entries: { wizard: { name: 'Wizard', hit_die: 6 } },
  }

  it.each([
    ["at(levels, 0, 'die')", 6],
    ["at(levels, -1, 'class')", 'fighter'],
    // A fractional index is floored, as floor() would.
    ["at(levels, 1.7, 'die')", 4],
    ["at(levels, 3, 'die')", ''],
    ["at(levels, -4, 'die')", ''],
    ["at(levels, 0, 'missing')", ''],
    ['at(langs, 1)', 'Dwarvish'],
    ["at(langs, 0, 'name')", ''],
    ['at(nothing, 0)', ''],
    ["at(classes, 0, 'hit_die')", 6],
    ["at(classes, 0, 'subclass')", 'evoker'],
    ["at(classes, 1, 'hit_die')", 8],
    ["at(classes, 2, 'hit_die')", ''],
    ["ref(at(classes, 0), 'name')", 'Wizard'],
    ["at(levels, 0, 'die') + at(levels, 1, 'die')", 10],
    ["at(levels, 5, 'die') + 1", 1],
    ["count_where(levels, 'class', at(levels, 0, 'class'))", 2],
  ])('%s evaluates to %s', (formula, expected) => {
    expect(evaluate(formula, context)).toBe(expected)
  })
})

describe('overriding computed values', () => {
  const DOC = {
    fields: { dexterity: { type: 'number', default: 14 } },
    computed: {
      dex_mod: 'floor((dexterity - 10) / 2)',
      armor_class: '10 + dex_mod',
    },
  }

  it('matches the server: an override replaces its formula', () => {
    expect(computeValues(DOC, { _overrides: { armor_class: 18 } }).armor_class).toBe(18)
  })

  it('and what depends on it follows', () => {
    expect(computeValues(DOC, { _overrides: { dex_mod: 5 } }).armor_class).toBe(15)
  })

  it('ignores an override of something not computed', () => {
    expect(computedOverrides(DOC, { _overrides: { dexterity: 1 } })).toEqual({})
  })
})

describe('per-row forms', () => {
  const entries = {
    'chain-mail': { name: 'Chain Mail', ac_base: 16, dex_cap: 0 },
    'scale-mail': { name: 'Scale Mail', ac_base: 14, dex_cap: 2 },
    leather: { name: 'Leather Armor', ac_base: 11 },
    shield: { name: 'Shield', ac_bonus: 2 },
  }
  const gear = (...picks: [string, boolean][]) =>
    picks.map(([ref, equipped]) => ({ _ref: ref, _per: { equipped } }))
  const ctx = (values: Record<string, unknown>) => ({
    dexterity_mod: 3,
    _entries: entries,
    ...values,
  })

  it('sums a row formula over rows matching a condition', () => {
    expect(
      evaluate(
        'sum_each(gear, row.ac_bonus, row.equipped)',
        ctx({ gear: gear(['shield', true], ['leather', true]) })
      )
    ).toBe(2)
    expect(
      evaluate('sum_each(gear, row.ac_bonus, row.equipped)', ctx({ gear: gear(['shield', false]) }))
    ).toBe(0)
  })

  it('mixes the row and the character in one formula', () => {
    const formula =
      'max_each(gear, row.ac_base + (row.dex_cap == 0 ? dexterity_mod : min(dexterity_mod, row.dex_cap)), ' +
      'row.equipped && row.ac_base > 0, 10 + dexterity_mod)'
    expect(evaluate(formula, ctx({ gear: gear(['scale-mail', true], ['leather', true]) }))).toBe(16)
  })

  it('falls back when no row matches', () => {
    const context = ctx({ gear: gear(['chain-mail', false]) })
    expect(evaluate('max_each(gear, row.ac_base, row.equipped, 10 + dexterity_mod)', context)).toBe(
      13
    )
    expect(evaluate('max_each(gear, row.ac_base, row.equipped)', context)).toBe(0)
    expect(evaluate('min_each(gear, row.ac_base)', context)).toBe(16)
  })

  it('counts matching rows', () => {
    const context = ctx({ gear: gear(['chain-mail', true], ['shield', true]) })
    expect(evaluate('count_each(gear, row.ac_base > 0)', context)).toBe(1)
    expect(evaluate('count_each(gear)', context)).toBe(2)
  })

  it('reads plain list rows and a single reference', () => {
    const attacks = [{ bonus: 5, magic: true }, { bonus: 3 }, 'junk']
    expect(evaluate('sum_each(attacks, row.bonus * 2, row.magic)', { attacks })).toBe(10)
    expect(evaluate('max_each(attacks, row.bonus)', { attacks })).toBe(5)
    expect(evaluate('sum_each(armor, row.ac_base)', ctx({ armor: { _ref: 'leather' } }))).toBe(11)
  })

  it('reads nonsense as zero', () => {
    expect(evaluate('sum_each(missing, row.x)', {})).toBe(0)
    expect(evaluate('sum_each(5, row.x)', {})).toBe(0)
    expect(evaluate('sum_each()', {})).toBe(0)
    expect(evaluate('sum_each(gear)', { gear: [{ x: 1 }] })).toBe(0)
    expect(evaluate('sum_each(gear, row.x, true, 1)', { gear: [{ x: 1 }] })).toBe(0)
  })

  it('scopes row to the form, nested forms seeing their own row', () => {
    expect(evaluate('row + sum_each(gear, row.x)', { row: 7, gear: [{ x: 1 }, { x: 2 }] })).toBe(10)
    const groups = [{ items: [{ x: 1 }, { x: 2 }] }, { items: [{ x: 5 }] }]
    expect(evaluate('sum_each(groups, max_each(row.items, row.x))', { groups })).toBe(7)
  })

  it('reads a picked entry’s id as row._ref, and ref() the entry alone', () => {
    const context = ctx({
      gear: [...gear(['shield', true], ['leather', false]), { _inline: true, name: 'Mine' }],
    })
    expect(evaluate("count_each(gear, row._ref == 'shield')", context)).toBe(1)
    expect(evaluate("count_each(gear, row._ref == '')", context)).toBe(0)
    expect(evaluate("ref(gear, '_ref')", context)).toBe('')
  })

  it('ignores rows past the limit', () => {
    const rows = Array.from({ length: MAX_EACH_ROWS + 50 }, () => ({ x: 1 }))
    expect(evaluate('sum_each(gear, row.x)', { gear: rows })).toBe(MAX_EACH_ROWS)
  })
})

describe('per-row work budget', () => {
  // Mirrors the backend's TestEachWorkBudget cases: the two evaluators must agree.
  const nested = (depth: number) => {
    let formula = 'row.x'
    for (let i = 0; i < depth; i += 1) formula = `sum_each(g, ${formula})`
    return formula
  }
  const rows = (count: number) => Array.from({ length: count }, () => ({ x: 1 }))

  it('stops nested forms at the budget', () => {
    const context = { g: rows(10) }
    expect(evaluate(nested(4), context)).toBe(10_000)
    expect(evaluate(nested(6), context, null)).toBeNull()
  })

  it('charges a row formula that rescans the list', () => {
    const context = { g: rows(500) }
    const scans = Array.from({ length: 50 }, () => "count_where(g, 'x')").join(' + ')
    expect(evaluate(`sum_each(g, ${scans})`, context, null)).toBeNull()
    expect(evaluate("sum_each(g, count_where(g, 'x'))", context)).toBe(250_000)
  })

  it('shares the budget across every form in one formula', () => {
    const context = { g: rows(1000) }
    expect(evaluate('sum_each(g, row.x)', context)).toBe(1000)
    const siblings = Array.from({ length: 600 }, () => 'sum_each(g, row.x)').join(' + ')
    expect(evaluate(siblings, context, null)).toBeNull()
    // A fresh evaluation starts with a fresh budget.
    expect(evaluate('sum_each(g, row.x)', context)).toBe(1000)
  })

  it('fits a realistic nested form', () => {
    const groups = Array.from({ length: 20 }, () => ({ items: rows(50) }))
    expect(evaluate('sum_each(groups, sum_each(row.items, row.x))', { groups })).toBe(1000)
  })

  it('charges reading a whole list or a long string', () => {
    const M = Array.from({ length: 350 }, (_, i) => ({ name: `item${i}`, w: i }))
    const context = { M, notes: ' '.repeat(300_000) + 'x' }
    expect(evaluate("count_each(M, count_each(M, '' == M))", context, null)).toBeNull()
    expect(evaluate('count_each(M, count_each(M, notes))', context, null)).toBeNull()
  })

  it('cuts a list past the row cap before walking it', () => {
    const context = { M: Array.from({ length: 100_000 }, () => ({})) }
    expect(evaluate('count_each(M)', context)).toBe(MAX_EACH_ROWS)
    expect(evaluate('count_each(M, count_each(M, false))', context, null)).toBeNull()
  })

  it('covers a whole sheet with one budget', () => {
    const formula = nested(4) // 10,000 rows, about 22,000 units
    const fields = { g: { type: 'list', columns: [{ key: 'x', type: 'number' }] } }
    const data = { g: rows(10) }
    expect(computeValues({ fields, computed: { c: formula } }, data)).toEqual({ c: 10_000 })
    const computed = Object.fromEntries(Array.from({ length: 100 }, (_, i) => [`c${i}`, formula]))
    const many = computeValues({ fields, computed }, data)
    expect(many.c0).toBe(10_000)
    expect(many.c99).toBe(0) // the sheet's budget ran out before it got here
  })

  it('covers every pass of a sheet with one budget', () => {
    const formula = nested(4) // 25 of these fit in one budget once, not twice
    const fields = { g: { type: 'list', columns: [{ key: 'x', type: 'number' }] } }
    const computed: Record<string, string> = { a: 'b + 1', b: 'a + 1' }
    for (let i = 0; i < 25; i += 1) computed[`c${i}`] = formula
    const values = computeValues({ fields, computed }, { g: rows(10) })
    expect(values.a).toBe(23) // the pair never settles, so every pass ran
    // Refused on the second pass, each keeps what the first worked out.
    for (let i = 0; i < 25; i += 1) expect(values[`c${i}`]).toBe(10_000)
  })

  it('never finds a list equal to text', () => {
    const context = { L: [{ tags: [] }, { tags: ['x'] }] }
    expect(evaluate("count_each(L, row.tags == '')", context)).toBe(0)
    expect(evaluate('count_each(L, row.tags == 0)', context)).toBe(1)
    expect(evaluate("L == ''", context)).toBe(false)
  })

  it('runs inside a computed sheet', () => {
    const DOC = {
      fields: { g: { type: 'list', columns: [{ key: 'x', type: 'number' }] } },
      computed: { total: { formula: 'sum_each(g, row.x)' } },
    }
    expect(computeValues(DOC, { g: rows(3) }).total).toBe(3)
  })
})

describe('at arity', () => {
  // Mirrors the backend's TestAtArity: a wrong number of arguments reads as 0 in both.
  it.each([
    ['at(L)', 0],
    ['at()', 0],
    ["at(L, 0, 'a', 'zz')", 0],
    ["at(L, 0, 'constructor')", ''],
    ["ref(L, 'a', 'b')", 0],
  ])('%s evaluates to %s', (formula, expected) => {
    expect(evaluate(formula, { L: [{ a: 1 }] })).toBe(expected)
  })
})
