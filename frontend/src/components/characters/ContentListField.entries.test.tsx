import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import ContentListField from './ContentListField'
import { SheetFormulaContext } from './sheetFormulaContext'

const mockBrowse = vi.fn()
vi.mock('../../api', () => ({
  content: { browse: (...args: unknown[]) => mockBrowse(...args) },
}))

// A content list's per-entry fields read their row - the entry with the
// character's per-entry values on top - as `row`: `visible_if` draws one only
// where it holds, `disabled_if` makes it read-only there, and a new row starts
// from each field's `default` and `default_from`.

const TYPE = {
  label: 'Item',
  fields: {
    name: { type: 'text' },
    attunement: { type: 'checkbox' },
    weight: { type: 'number' },
  },
}

const ENTRIES = {
  flame: { name: 'Flame Tongue', attunement: true, weight: 3 },
  dagger: { name: 'Dagger', attunement: false, weight: 1 },
  boots: { name: 'Boots', attunement: true, weight: 1 },
}

const DEFINITION = {
  type: 'content_list',
  label: 'Magic items',
  content_type: 'item',
  allow_freeform: true,
  // A table, so each per-entry field has a column heading.
  display_columns: ['weight'],
  per_entry_fields: {
    attuned: {
      type: 'checkbox',
      label: 'Attuned',
      visible_if: 'row.heavy || row.attunement',
      disabled_if: "not row.attuned && count_refs(magic_items, 'attuned') >= limit",
    },
    qty: { type: 'number', label: 'Qty', default: 1 },
    carried: { type: 'number', label: 'Carried', default_from: 'row.weight * row.qty' },
  },
  row_computed: { heavy: 'row.weight > 2' },
}

beforeEach(() => {
  vi.clearAllMocks()
  mockBrowse.mockResolvedValue({
    entries: [
      { entry_id: 'boots', source: 'srd', name: 'Boots', data: ENTRIES.boots, display: '' },
    ],
    total: 1,
    page: 1,
    page_size: 50,
    filters_available: {},
  })
})

const renderList = (
  value: unknown[],
  props: Partial<ComponentProps<typeof ContentListField>> = {},
  sheet: Record<string, unknown> | null = { limit: 1, magic_items: value, _entries: ENTRIES }
) =>
  render(
    <SheetFormulaContext.Provider value={sheet}>
      <ContentListField
        name="magic_items"
        definition={DEFINITION}
        value={value}
        entries={ENTRIES}
        schemaId="demo"
        typeDefinition={TYPE}
        {...props}
      />
    </SheetFormulaContext.Provider>
  )

const rowOf = (name: string) => screen.getByText(name).closest('tr')!

describe('ContentListField per-entry conditions', () => {
  it('draws a per-entry field only on the rows its visible_if holds for', () => {
    renderList([{ _ref: 'flame', _per: { attuned: true } }, { _ref: 'dagger' }])
    expect(screen.getByRole('columnheader', { name: 'Attuned' })).toBeInTheDocument()
    expect(rowOf('Flame Tongue').querySelector('input[type="checkbox"]')).not.toBeNull()
    expect(rowOf('Dagger').querySelector('input[type="checkbox"]')).toBeNull()
  })

  it('leaves out the column of a field hidden on every row', () => {
    renderList([{ _ref: 'dagger' }])
    expect(screen.queryByRole('columnheader', { name: 'Attuned' })).toBeNull()
    expect(screen.getByRole('columnheader', { name: 'Qty' })).toBeInTheDocument()
  })

  it('shows a field read-only where its disabled_if holds', async () => {
    const onChange = vi.fn()
    renderList([{ _ref: 'flame', _per: { attuned: true } }, { _ref: 'boots' }], { onChange })
    // The limit is reached: the boots cannot be attuned, the flame tongue can
    // still be let go.
    expect(rowOf('Boots').querySelector('input[type="checkbox"]')).toBeNull()
    await userEvent.click(rowOf('Flame Tongue').querySelector('input[type="checkbox"]')!)
    expect(onChange).toHaveBeenCalledWith([
      { _ref: 'flame', _per: { attuned: false } },
      { _ref: 'boots' },
    ])
  })

  it('reads the list itself when drawn outside a sheet', () => {
    const definition = {
      ...DEFINITION,
      per_entry_fields: {
        attuned: {
          type: 'checkbox',
          label: 'Attuned',
          disabled_if: "not row.attuned && count_refs(magic_items, 'attuned') >= 1",
        },
      },
    }
    renderList(
      [{ _ref: 'flame', _per: { attuned: true } }, { _ref: 'boots' }],
      { definition },
      null
    )
    expect(rowOf('Boots').querySelector('input[type="checkbox"]')).toBeNull()
    expect(rowOf('Flame Tongue').querySelector('input[type="checkbox"]')).not.toBeNull()
  })
})

describe('ContentListField new rows', () => {
  it('starts a picked entry from its per-entry defaults, worked out on the entry', async () => {
    const onChange = vi.fn()
    renderList([], { onChange })
    await userEvent.click(screen.getByText(/Browse catalog/i))
    await userEvent.click(await screen.findByLabelText(/Add to sheet/i))
    expect(onChange).toHaveBeenCalledWith([
      { _ref: 'boots', _source: 'srd', _per: { qty: 1, carried: 1 } },
    ])
  })

  it('starts a freeform entry the same way', async () => {
    const onChange = vi.fn()
    renderList([], { onChange })
    await userEvent.click(screen.getByText(/Add custom/i))
    // Nothing typed yet: no weight, which reads as 0.
    expect(onChange).toHaveBeenCalledWith([
      { _inline: true, name: '', _per: { qty: 1, carried: 0 } },
    ])
  })
})
