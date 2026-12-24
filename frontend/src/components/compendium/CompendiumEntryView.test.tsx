import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import CompendiumEntryView from './CompendiumEntryView'
import { SPELL_TYPE, entry } from '../../test/compendiumFixtures'

const mockEntry = vi.fn()
const mockRelated = vi.fn()
vi.mock('../../api', () => ({
  compendium: {
    entry: (...a: unknown[]) => mockEntry(...a),
    related: (...a: unknown[]) => mockRelated(...a),
  },
}))

const renderIt = () =>
  render(
    <MemoryRouter>
      <CompendiumEntryView systemId="s1" contentType="spell" entryId="fireball" />
    </MemoryRouter>
  )

beforeEach(() => {
  mockEntry.mockReset()
  mockRelated.mockReset().mockResolvedValue({ groups: [] })
})

describe('CompendiumEntryView', () => {
  it('shows the entry’s values, keeping paragraphs and leaving out empty ones', async () => {
    mockEntry.mockResolvedValue({ ...entry(), type_definition: SPELL_TYPE })
    renderIt()
    expect(await screen.findByRole('heading', { name: 'Fireball' })).toBeInTheDocument()
    expect(screen.getByText('Spell · Evocation 3')).toBeInTheDocument()
    expect(screen.getByText('Evocation')).toBeInTheDocument()
    expect(screen.getByText(/Big boom/)).toBeInTheDocument()
    // No subschool, so no empty cell for it.
    expect(screen.queryByText('Subschool')).toBeNull()
    expect(screen.getByRole('link', { name: /Back to Spells/ })).toHaveAttribute(
      'href',
      '/library/system/s1/compendium/spell'
    )
  })

  it('names the ruleset a house entry comes from', async () => {
    mockEntry.mockResolvedValue({
      ...entry({ ruleset: true, ruleset_name: 'House rules' }),
      type_definition: SPELL_TYPE,
    })
    renderIt()
    expect(await screen.findByText(/from House rules/)).toBeInTheDocument()
  })

  it('leaves out fields that only hold other entries’ ids', async () => {
    mockEntry.mockResolvedValue({
      ...entry({ data: { name: 'Druid', feature_ids: 'druidic', guild_id: 'G-7' } }),
      id_fields: ['feature_ids'],
      type_definition: {
        ...SPELL_TYPE,
        fields: {
          name: { type: 'text' },
          feature_ids: { type: 'text', label: 'Feature IDs' },
          guild_id: { type: 'text', label: 'Guild' },
        },
      },
    })
    renderIt()
    expect(await screen.findByText('G-7')).toBeInTheDocument()
    expect(screen.queryByText('Feature IDs')).toBeNull()
  })

  it('lists the entries it is linked to', async () => {
    mockEntry.mockResolvedValue({ ...entry(), type_definition: SPELL_TYPE })
    mockRelated.mockResolvedValue({
      groups: [
        {
          content_type: 'class',
          label: 'Class',
          label_plural: 'Classes',
          entries: [
            { entry_id: 'wizard', name: 'Wizard', content_type: 'class', origin: 'demo-srd' },
          ],
        },
      ],
    })
    renderIt()
    expect(await screen.findByRole('link', { name: 'Wizard' })).toHaveAttribute(
      'href',
      '/library/system/s1/compendium/class/wizard?origin=demo-srd'
    )
  })

  it('says why an entry could not load', async () => {
    mockEntry.mockRejectedValue(new Error('Entry not found'))
    renderIt()
    expect(await screen.findByRole('alert')).toHaveTextContent('Entry not found')
  })
})
