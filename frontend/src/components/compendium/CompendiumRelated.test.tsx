import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CompendiumRelated from './CompendiumRelated'

const mockRelated = vi.fn()
vi.mock('../../api', () => ({
  compendium: { related: (...a: unknown[]) => mockRelated(...a) },
}))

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

const group = (contentType: string, label: string, entries: unknown[]) => ({
  content_type: contentType,
  label,
  label_plural: `${label}s`,
  entries,
})

const tree = (entryId = 'druid') => (
  <MemoryRouter>
    <CompendiumRelated systemId="s1" contentType="class" entryId={entryId} origin="srd" />
  </MemoryRouter>
)

beforeEach(() => {
  mockRelated.mockReset()
})

describe('CompendiumRelated', () => {
  it('lists linked entries by kind, each opening its own page', async () => {
    mockRelated.mockResolvedValue({
      groups: [
        group('feature', 'Feature', [
          linked('feature', 'Druidic', { display: 'Druid 1' }),
          linked('feature', 'Wild Shape'),
        ]),
        group('background', 'Background', [
          linked('background', 'Hermit', { ruleset: true, ruleset_name: 'House rules' }),
        ]),
      ],
    })
    render(tree())
    const section = await screen.findByRole('region', { name: 'Related' })
    expect(mockRelated).toHaveBeenCalledWith('s1', 'class', 'druid', 'srd')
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

  it('names an entry that has no name by its id', async () => {
    mockRelated.mockResolvedValue({
      groups: [group('class', 'Class', [linked('class', '', { entry_id: 'nameless' })])],
    })
    render(tree())
    expect(await screen.findByRole('link', { name: 'nameless' })).toBeInTheDocument()
  })

  it('shows a long list a dozen at a time until asked for all of it', async () => {
    const spells = Array.from({ length: 30 }, (_, n) => linked('spell', `Spell ${n}`))
    mockRelated.mockResolvedValue({ groups: [group('spell', 'Spell', spells)] })
    const user = userEvent.setup()
    render(tree())
    expect(await screen.findAllByRole('link')).toHaveLength(12)
    await user.click(screen.getByRole('button', { name: 'Show all 30 Spells' }))
    expect(screen.getAllByRole('link')).toHaveLength(30)
    await user.click(screen.getByRole('button', { name: 'Show fewer Spells' }))
    expect(screen.getAllByRole('link')).toHaveLength(12)
  })

  it('shows nothing when there are no links, or they could not be read', async () => {
    mockRelated.mockResolvedValueOnce({
      groups: [group('spell', 'Spell', [linked('spell', 'Hum')])],
    })
    const { rerender, container } = render(tree())
    expect(await screen.findByRole('link', { name: 'Hum' })).toBeInTheDocument()
    mockRelated.mockRejectedValueOnce(new Error('no'))
    rerender(tree('bard'))
    await waitFor(() => expect(container).toBeEmptyDOMElement())
    expect(mockRelated).toHaveBeenLastCalledWith('s1', 'class', 'bard', 'srd')
  })
})
