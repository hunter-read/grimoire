import { describe, it, expect } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import type { Schema } from '../../api'
import CompendiumRelated from './CompendiumRelated'

const linked = (contentType: string, name: string, overrides: Record<string, unknown> = {}) => ({
  entry_id: name.toLowerCase().replaceAll(' ', '-'),
  name,
  content_type: contentType,
  display: '',
  ruleset: false,
  ruleset_name: '',
  origin: 'srd',
  ...overrides,
})

const group = (
  contentType: string,
  label: string,
  entries: Schema<'CompendiumRelatedEntry'>[]
) => ({
  content_type: contentType,
  label,
  label_plural: `${label}s`,
  entries,
})

const tree = (groups: Schema<'CompendiumRelatedGroup'>[]) => (
  <MemoryRouter>
    <CompendiumRelated systemId="s1" groups={groups} />
  </MemoryRouter>
)

describe('CompendiumRelated', () => {
  it('lists linked entries by kind, each opening its own page', () => {
    render(
      tree([
        group('feature', 'Feature', [
          linked('feature', 'Druidic', { display: 'Druid 1' }),
          linked('feature', 'Wild Shape'),
        ]),
        group('background', 'Background', [
          linked('background', 'Hermit', { ruleset: true, ruleset_name: 'House rules' }),
        ]),
      ])
    )
    const section = screen.getByRole('region', { name: 'Related' })
    expect(within(section).getByRole('heading', { name: /Features/ })).toHaveTextContent(
      'Features2'
    )
    // One entry is not a plural.
    expect(within(section).getByRole('heading', { name: 'Background' })).toBeInTheDocument()
    expect(within(section).getByRole('link', { name: /Druidic/ })).toHaveAttribute(
      'href',
      '/library/system/s1/compendium/feature/druidic?origin=srd'
    )
    expect(within(section).getByText('Druid 1')).toBeInTheDocument()
    expect(within(section).getByText('from House rules')).toBeInTheDocument()
  })

  it('names an entry that has no name by its id', () => {
    render(tree([group('class', 'Class', [linked('class', '', { entry_id: 'nameless' })])]))
    expect(screen.getByRole('link', { name: 'nameless' })).toBeInTheDocument()
  })

  it('shows a long list a dozen at a time until asked for all of it', async () => {
    const spells = Array.from({ length: 30 }, (_, n) => linked('spell', `Spell ${n}`))
    const user = userEvent.setup()
    render(tree([group('spell', 'Spell', spells)]))
    expect(screen.getAllByRole('link')).toHaveLength(12)
    await user.click(screen.getByRole('button', { name: 'Show all 30 Spells' }))
    expect(screen.getAllByRole('link')).toHaveLength(30)
    await user.click(screen.getByRole('button', { name: 'Show fewer Spells' }))
    expect(screen.getAllByRole('link')).toHaveLength(12)
  })

  it('shows nothing when there are no links', () => {
    const { container } = render(tree([]))
    expect(container).toBeEmptyDOMElement()
  })
})
