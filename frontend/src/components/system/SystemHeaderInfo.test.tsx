import { describe, it, expect } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import type { Schema } from '../../api'
import SystemHeaderInfo from './SystemHeaderInfo'

type System = Schema<'SystemDetail'>

const makeSystem = (overrides: Partial<System> = {}): System =>
  ({
    id: 'sys-1',
    name: 'Mothership',
    publishers: [],
    genres: [],
    tags: [],
    dice_materials: [],
    ...overrides,
  }) as unknown as System

const renderInfo = (
  system: System,
  compendium: Schema<'CompendiumSummary'> | null | undefined = undefined
) =>
  render(
    <MemoryRouter>
      <SystemHeaderInfo system={system} compendium={compendium} />
    </MemoryRouter>
  )

describe('SystemHeaderInfo', () => {
  it('shows just the name for a bare system', () => {
    renderInfo(makeSystem())
    expect(screen.getByRole('heading', { level: 1, name: 'Mothership' })).toBeInTheDocument()
    expect(screen.queryByText(/Published by/)).toBeNull()
    expect(screen.queryByText(/Character sheets/)).toBeNull()
  })

  it('lists publishers, linking those with a url', () => {
    renderInfo(
      makeSystem({
        publishers: [
          { name: 'Tuesday Knight Games', url: 'https://example.test/tkg' },
          { name: 'Small Press', url: null },
        ] as System['publishers'],
      })
    )
    expect(screen.getByText(/Published by/)).toBeInTheDocument()
    const link = screen.getByRole('link', { name: /Tuesday Knight Games/ })
    expect(link).toHaveAttribute('href', 'https://example.test/tkg')
    expect(link).toHaveAttribute('target', '_blank')
    expect(screen.getByText(/Small Press/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Small Press/ })).toBeNull()
  })

  it('shows genres before tags, falling back to the single genre', () => {
    const { unmount } = renderInfo(makeSystem({ genres: ['Horror', 'Sci-Fi'], tags: ['space'] }))
    const items = within(screen.getByRole('list', { name: 'Genres and tags' })).getAllByRole(
      'listitem'
    )
    expect(items.map((li) => li.textContent)).toEqual(['Horror', 'Sci-Fi', 'Space'])
    unmount()

    renderInfo(makeSystem({ genres: [], genre: 'Fantasy' }))
    expect(
      within(screen.getByRole('list', { name: 'Genres and tags' })).getAllByRole('listitem')
    ).toHaveLength(1)
    expect(screen.getByText('Fantasy')).toBeInTheDocument()
  })

  it('shows the parent, family, license and year metadata line', () => {
    renderInfo(
      makeSystem({
        parent_system: 'Cyberpunk',
        edition: 'Red',
        system_family: 'Interlock',
        license: 'CC-BY',
        year: 2020,
      })
    )
    expect(screen.getByText('Cyberpunk Red')).toBeInTheDocument()
    expect(screen.getByText('Interlock')).toBeInTheDocument()
    expect(screen.getByText('CC-BY')).toBeInTheDocument()
    expect(screen.getByText('2020')).toBeInTheDocument()
  })

  it('shows dice/materials, the description and the compendium sheets', () => {
    renderInfo(makeSystem({ dice_materials: ['d100', 'd10'], description: 'Space horror.' }), {
      system_id: 'sys-1',
      packs: [],
      content_types: [],
      sheets: [{ schema_id: 'ms', name: 'Mothership Sheet', available: true }],
    } as unknown as Schema<'CompendiumSummary'>)
    expect(screen.getByText('d100')).toBeInTheDocument()
    expect(screen.getByText('d10')).toBeInTheDocument()
    expect(screen.getByText('Space horror.')).toBeInTheDocument()
    expect(screen.getByText(/Character sheets/)).toBeInTheDocument()
  })
})
