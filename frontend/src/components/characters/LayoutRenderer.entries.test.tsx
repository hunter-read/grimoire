import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import LayoutRenderer from './LayoutRenderer'
import type { LayoutNode } from './LayoutRenderer'

vi.mock('../../api', () => ({ characters: {} }))

// A <g-repeat> over a content_list reads each entry as `row`: the catalog entry
// with the character's per-entry values on top, its id as `_ref`, and the
// list's `row_computed` values. Its per-entry fields are edited in place and
// honour their own `visible_if` and `disabled_if`.

const ENTRIES = {
  flame: { name: 'Flame Tongue', attunement: true, attack_bonus: 0 },
  dagger: { name: 'Dagger +1', attunement: false, attack_bonus: 1 },
  boots: { name: 'Boots', attunement: true, attack_bonus: 0 },
}

const DOCUMENT = {
  fields: {
    name: { type: 'text', label: 'Name' },
    proficiency: { type: 'number' },
    magic_items: {
      type: 'content_list',
      content_type: 'item',
      per_entry_fields: {
        attuned: {
          type: 'checkbox',
          label: 'Attuned',
          visible_if: 'row.attunement',
          disabled_if: "not row.attuned && count_refs(magic_items, 'attuned') >= 1",
        },
        equipped: { type: 'checkbox', label: 'Equipped', default_from: 'true' },
      },
      row_computed: { to_hit: 'proficiency + row.attack_bonus' },
    },
    gear: {
      type: 'list',
      columns: [
        { key: 'item', type: 'text', label: 'Item' },
        { key: 'qty', type: 'number', label: 'Qty' },
      ],
    },
  },
}

const ITEMS = [
  { _ref: 'flame', _per: { attuned: true, equipped: true } },
  { _ref: 'dagger', _per: { equipped: true } },
  { _ref: 'boots' },
  { _inline: true, name: 'Lucky Coin', attack_bonus: 0 },
]

const text = (value: string): LayoutNode => ({ text: value })
const formula = (source: string): LayoutNode => ({ tag: 'g-value', attrs: { formula: source } })
const repeat = (children: LayoutNode[], attrs: Record<string, string> = {}): LayoutNode[] => [
  {
    tag: 'g-repeat',
    attrs: { over: 'magic_items', ...attrs },
    children: [{ tag: 'p', attrs: { class: 'row' }, children }],
  },
]

const renderLayout = (
  ast: LayoutNode[],
  props: Partial<ComponentProps<typeof LayoutRenderer>> = {}
) => {
  const data = { name: 'Vex', proficiency: 3, magic_items: ITEMS, gear: [], ...props.data }
  return render(
    <LayoutRenderer
      ast={ast}
      document={DOCUMENT}
      computed={{}}
      entries={ENTRIES}
      {...props}
      data={data}
      context={{ ...data, _entries: ENTRIES }}
    />
  )
}

const rowsText = (container: HTMLElement) =>
  [...container.querySelectorAll('p.row')].map((row) => row.textContent)

describe('<g-repeat> over a content_list', () => {
  it('reads each entry with its per-entry values, id and row values as row', () => {
    const { container } = renderLayout(
      repeat([
        formula('row.name'),
        text(' '),
        formula('row._ref'),
        text(' '),
        formula('signed(row.to_hit)'),
        text(' '),
        formula('row.equipped'),
      ])
    )
    expect(rowsText(container)).toEqual([
      'Flame Tongue flame +3 ✓',
      'Dagger +1 dagger +4 ✓',
      // Unset, a value reads as 0, as anywhere in a formula.
      'Boots boots +3 0',
      'Lucky Coin 0 +3 0',
    ])
  })

  it('keeps the character’s own names: an entry is read through row only', () => {
    const { container } = renderLayout(
      repeat([{ tag: 'g-value', attrs: { name: 'name' } }, text('/'), formula('row.name')])
    )
    expect(rowsText(container)[0]).toBe('Vex/Flame Tongue')
  })

  it('draws only the rows where picks', () => {
    const { container } = renderLayout(
      repeat([formula('row.name')], { where: 'row.equipped && row.attack_bonus > 0' })
    )
    expect(rowsText(container)).toEqual(['Dagger +1'])
  })

  it('draws no row for a where that cannot be worked out', () => {
    const { container } = renderLayout(repeat([formula('row.name')], { where: 'row.(' }))
    expect(rowsText(container)).toEqual([])
  })

  it('can leave the freeform entries out', () => {
    const { container } = renderLayout(repeat([formula('row.name')], { where: 'not row._inline' }))
    expect(rowsText(container)).toEqual(['Flame Tongue', 'Dagger +1', 'Boots'])
  })

  it('draws an entry not to hand with what the character set on it', () => {
    const { container } = renderLayout(repeat([formula('row._ref'), formula('row.attuned')]), {
      data: { magic_items: [{ _ref: 'wish', _per: { attuned: true } }, null, 'junk'] },
    })
    expect(rowsText(container)).toEqual(['wish✓'])
  })

  it('edits a per-entry field of the row it sits in', async () => {
    const onChange = vi.fn()
    renderLayout(repeat([{ tag: 'g-field', attrs: { name: 'equipped' } }]), { onChange })
    const boxes = screen.getAllByRole('checkbox', { name: 'Equipped' })
    // A per-entry default_from was worked out when the entry was added: an
    // empty value is not drawn as a derived one.
    expect(boxes.map((box) => (box as HTMLInputElement).checked)).toEqual([
      true,
      true,
      false,
      false,
    ])
    await userEvent.click(boxes[2])
    expect(onChange).toHaveBeenCalledWith('magic_items', [
      ITEMS[0],
      ITEMS[1],
      { _ref: 'boots', _per: { equipped: true } },
      ITEMS[3],
    ])
  })

  it('draws a per-entry field only where its visible_if holds, read-only where disabled_if does', async () => {
    const onChange = vi.fn()
    const { container } = renderLayout(
      repeat([formula('row.name'), { tag: 'g-field', attrs: { name: 'attuned' } }]),
      { onChange }
    )
    const rows = [...container.querySelectorAll('p.row')]
    // Only the items needing attunement have the box: the others draw nothing.
    expect(rows[1].textContent).toBe('Dagger +1')
    expect(rows[3].textContent).toBe('Lucky Coin')
    // One item is attuned already: the limit locks the boots' box, shown as
    // its value, not the flame tongue's, which can still be let go.
    expect(rows.map((row) => !!row.querySelector('input'))).toEqual([true, false, false, false])
    expect(rows[2].textContent).not.toBe('Boots')
    await userEvent.click(rows[0].querySelector('input')!)
    expect(onChange).toHaveBeenCalledWith('magic_items', [
      { _ref: 'flame', _per: { attuned: false, equipped: true } },
      ITEMS[1],
      ITEMS[2],
      ITEMS[3],
    ])
  })

  it('reads a list row as row too, and where picks its rows', () => {
    const gear = [
      { item: 'Rope', qty: 1 },
      { item: 'Torch', qty: 5 },
    ]
    const { container } = render(
      <LayoutRenderer
        ast={[
          {
            tag: 'g-repeat',
            attrs: { over: 'gear', where: 'row.qty > 1' },
            children: [
              {
                tag: 'p',
                attrs: { class: 'row' },
                children: [formula("concat(row.item, ' x', qty)")],
              },
            ],
          },
        ]}
        document={DOCUMENT}
        data={{ gear }}
        computed={{}}
      />
    )
    expect(rowsText(container)).toEqual(['Torch x5'])
  })
})

describe('a column called row', () => {
  it('keeps reading its own cell inside a repeat over its list', () => {
    const document = {
      fields: { grid: { type: 'list', columns: [{ key: 'row', type: 'number', label: 'Row' }] } },
    }
    const { container } = render(
      <LayoutRenderer
        ast={[
          {
            tag: 'g-repeat',
            attrs: { over: 'grid' },
            children: [
              {
                tag: 'p',
                attrs: { class: 'row' },
                children: [{ tag: 'g-value', attrs: { name: 'row' } }, formula('row * 2')],
              },
            ],
          },
        ]}
        document={document}
        data={{ grid: [{ row: 3 }] }}
        computed={{}}
      />
    )
    expect(rowsText(container)).toEqual(['36'])
  })
})

describe('<g-value formula>', () => {
  it('shows an expression’s value, and a dash for one that cannot be worked out', () => {
    const { container } = render(
      <LayoutRenderer
        ast={[
          { tag: 'p', attrs: { class: 'row' }, children: [formula('signed(proficiency * 2)')] },
          { tag: 'p', attrs: { class: 'row' }, children: [formula('proficiency +')] },
        ]}
        document={DOCUMENT}
        data={{ proficiency: 3 }}
        computed={{}}
      />
    )
    expect(rowsText(container)).toEqual(['+6', '—'])
  })
})
