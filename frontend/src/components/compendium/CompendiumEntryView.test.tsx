import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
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

  describe('names in the entry itself', () => {
    const linked = (type: string, id: string, name: string) => ({
      entry_id: id,
      name,
      content_type: type,
      origin: 'tcoe',
    })
    const armorer = {
      ...entry({
        entry_id: 'armorer',
        name: 'Armorer',
        content_type: 'subclass',
        data: {
          name: 'Armorer',
          class: 'Artificer',
          tier: 'Artificer',
          features: 'Arcane Armor, Armor Model',
          description:
            'An Artificer in armor.\n\nFeatures: Arcane Armor (3rd), Extra Attack (5th).',
        },
      }),
      type_definition: {
        name: 'subclass',
        fields: {
          name: { type: 'text' },
          class: { type: 'text', label: 'Class' },
          tier: { type: 'text', label: 'Tier' },
          features: { type: 'text', label: 'Features' },
          description: { type: 'textarea', label: 'Description' },
        },
      },
    }
    const related = {
      groups: [
        {
          content_type: 'class',
          label: 'Class',
          label_plural: 'Classes',
          entries: [linked('class', 'artificer', 'Artificer')],
        },
        {
          content_type: 'feature',
          label: 'Feature',
          label_plural: 'Features',
          entries: [
            linked('feature', 'arcane-armor', 'Arcane Armor'),
            linked('feature', 'armor-model', 'Armor Model'),
            linked('feature', 'armorer-extra-attack', 'Extra Attack'),
          ],
        },
      ],
      fields: { class: ['class'], features: ['feature'] },
    }
    const field = (label: string) =>
      within(screen.getByText(label, { selector: 'label' }).closest<HTMLElement>('.gc-field')!)

    it('open the entries they name', async () => {
      mockEntry.mockResolvedValue(armorer)
      mockRelated.mockResolvedValue(related)
      renderIt()
      await screen.findByRole('region', { name: 'Related' })
      expect(field('Class').getByRole('link', { name: 'Artificer' })).toHaveAttribute(
        'href',
        '/library/system/s1/compendium/class/artificer?origin=tcoe'
      )
      expect(field('Features').getAllByRole('link')).toHaveLength(2)
      // Only the line that lists features, not the sentence naming the class.
      expect(
        field('Description')
          .getAllByRole('link')
          .map((link) => link.textContent)
      ).toEqual(['Arcane Armor', 'Extra Attack'])
      expect(
        field('Description').getByText(/An Artificer in armor\.\s+Features: .*\(3rd\), .*\(5th\)\./)
      ).toBeInTheDocument()
      // The same word in a field that names no entry is only a word.
      expect(field('Tier').queryByRole('link')).toBeNull()
    })

    it('go to that entry when clicked', async () => {
      mockEntry.mockImplementation((_system, type, id) =>
        Promise.resolve(
          id === 'armorer' ? armorer : { ...armorer, entry_id: id, name: 'Artificer!' }
        )
      )
      let answer: (value: unknown) => void = () => {}
      mockRelated.mockImplementation((_system, _type, id) =>
        id === 'armorer' ? Promise.resolve(related) : new Promise((resolve) => (answer = resolve))
      )
      const Page = () => {
        const { type = '', id = '' } = useParams()
        return <CompendiumEntryView systemId="s1" contentType={type} entryId={id} />
      }
      render(
        <MemoryRouter initialEntries={['/library/system/s1/compendium/subclass/armorer']}>
          <Routes>
            <Route path="/library/system/s1/compendium/:type/:id" element={<Page />} />
          </Routes>
        </MemoryRouter>
      )
      await screen.findByRole('region', { name: 'Related' })
      await userEvent.click(field('Class').getByRole('link', { name: 'Artificer' }))
      expect(await screen.findByRole('heading', { name: 'Artificer!' })).toBeInTheDocument()
      // The last entry's links do not linger while this one's are found.
      expect(screen.queryByRole('region', { name: 'Related' })).toBeNull()
      expect(field('Features').queryByRole('link')).toBeNull()
      await act(async () => answer(related))
      expect(field('Features').getAllByRole('link')).toHaveLength(2)
    })

    it('stay text when the links could not be read', async () => {
      mockEntry.mockResolvedValue(armorer)
      mockRelated.mockRejectedValue(new Error('no'))
      renderIt()
      expect(await screen.findByText('Arcane Armor, Armor Model')).toBeInTheDocument()
      expect(screen.getAllByRole('link')).toHaveLength(1)
    })
  })

  it('says why an entry could not load', async () => {
    mockEntry.mockRejectedValue(new Error('Entry not found'))
    renderIt()
    expect(await screen.findByRole('alert')).toHaveTextContent('Entry not found')
  })
})
