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
})
