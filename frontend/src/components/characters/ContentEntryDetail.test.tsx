import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import ContentEntryDetail from './ContentEntryDetail'

describe('ContentEntryDetail', () => {
  it('keeps the line breaks of plain text, and leaves Markdown to make its own', () => {
    render(
      <ContentEntryDetail
        entry={{ data: { plain: 'One\n\nTwo', attacks: '- **Claw**\n- Bite' } }}
        typeDefinition={{
          fields: {
            plain: { type: 'textarea', label: 'Plain' },
            attacks: { type: 'textarea', label: 'Attacks', format: 'markdown' },
          },
        }}
      />
    )
    const cell = (label: string) =>
      screen.getByText(label).closest<HTMLElement>('.gc-field')!.parentElement!
    expect(cell('Plain').style.whiteSpace).toBe('pre-wrap')
    expect(cell('Attacks').style.whiteSpace).toBe('')
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
  })

  it('gives a long value the row when the entry is read, not in a picker', () => {
    const show = (hideEmpty: boolean) => (
      <ContentEntryDetail
        hideEmpty={hideEmpty}
        entry={{
          data: {
            rows: [{ a: 1 }, { a: 2 }, { a: 3 }],
            short: 'Druid',
            long: 'Rage, Reckless Attack, Danger Sense, Fast Movement',
          },
        }}
        typeDefinition={{
          fields: {
            rows: { type: 'text', label: 'Rows' },
            short: { type: 'text', label: 'Short' },
            long: { type: 'text', label: 'Long' },
          },
        }}
      />
    )
    const column = (label: string) =>
      screen.getByText(label).closest<HTMLElement>('.gc-field')!.parentElement!.style.gridColumn
    const { rerender } = render(show(true))
    expect(column('Long')).toBe('1 / -1')
    expect(column('Short')).toBe('')
    expect(column('Rows')).toBe('')
    rerender(show(false))
    expect(column('Long')).toBe('')
  })
})
