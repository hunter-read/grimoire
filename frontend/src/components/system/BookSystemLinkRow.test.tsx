import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import BookSystemLinkRow from './BookSystemLinkRow'
import type { BookSystemLinkRowProps } from './BookSystemLinkRow'

const mockGet: Mock = vi.fn()

vi.mock('../../api', () => ({
  client: { get: (...a: unknown[]) => mockGet(...a) },
}))

const FACETS = ['/systems/{system_id}/book-facets', { path: { system_id: 's-pf' } }]

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: { name?: string; category?: string }) =>
      o?.name ? `${k}:${o.name}` : o?.category ? `${k}:${o.category}` : k,
  }),
}))

const link = {
  id: 's-pf',
  name: 'Pathfinder',
  game_type: 'ttrpg',
  is_one_page: false,
  category: null as string | null,
}

const renderRow = (props: Partial<BookSystemLinkRowProps> = {}) => {
  const onCategory = vi.fn()
  const onRemove = vi.fn()
  render(
    <MemoryRouter>
      <BookSystemLinkRow
        link={link}
        ownCategory="core"
        busy={false}
        onCategory={onCategory}
        onRemove={onRemove}
        {...props}
      />
    </MemoryRouter>
  )
  return { onCategory, onRemove }
}

const picker = () =>
  screen.getByRole('combobox', { name: 'bookLinks.category:Pathfinder' }) as HTMLInputElement
const optionLabels = () => screen.getAllByRole('option').map((o) => o.textContent)

beforeEach(() => {
  vi.clearAllMocks()
  mockGet.mockResolvedValue({ categories: ['supplement', 'crossover', 'core'] })
})

describe('BookSystemLinkRow', () => {
  it('links to the shelf and shows the book’s own category by default', () => {
    renderRow()
    expect(screen.getByRole('link', { name: 'Pathfinder' }).getAttribute('href')).toBe(
      '/library/system/s-pf'
    )
    expect(picker().value).toBe('bookLinks.ownCategory:Core Rulebooks')
    // Nothing is fetched until the picker is used.
    expect(mockGet).not.toHaveBeenCalled()
  })

  it('offers the built-ins, then the shelf’s own, fetched once on first focus', async () => {
    renderRow()
    await userEvent.click(picker())
    expect(mockGet).toHaveBeenCalledWith(...FACETS)
    await screen.findByRole('option', { name: 'crossover' })
    const labels = optionLabels()
    expect(labels[0]).toBe('bookLinks.ownCategory:Core Rulebooks')
    // Built-ins come first, the ones the shelf has no books in yet included.
    expect(labels.slice(1, 5)).toEqual([
      'Core Rulebooks',
      'Starter Set',
      'Supplements & Sourcebooks',
      'Adventures & Modules',
    ])
    expect(labels.at(-1)).toBe('crossover')
    expect(labels.filter((l) => l === 'Core Rulebooks')).toHaveLength(1)
    await userEvent.tab()
    await userEvent.click(picker())
    expect(mockGet).toHaveBeenCalledTimes(1)
  })

  it('picks a shelf category, or a new one typed in', async () => {
    const { onCategory } = renderRow()
    await userEvent.click(picker())
    await userEvent.click(await screen.findByRole('option', { name: 'crossover' }))
    expect(onCategory).toHaveBeenCalledWith('crossover')
    await userEvent.click(picker())
    await userEvent.type(picker(), 'Planar Travel{Enter}')
    expect(onCategory).toHaveBeenLastCalledWith('planar-travel')
  })

  it('puts the book back under its own category', async () => {
    const { onCategory } = renderRow({ link: { ...link, category: 'crossover' } })
    expect(picker().value).toBe('crossover')
    await userEvent.click(picker())
    await userEvent.click(
      await screen.findByRole('option', { name: 'bookLinks.ownCategory:Core Rulebooks' })
    )
    expect(onCategory).toHaveBeenCalledWith(null)
  })

  it('ignores a pick while busy', async () => {
    const { onCategory } = renderRow({ busy: true, link: { ...link, category: 'crossover' } })
    await userEvent.click(picker())
    await userEvent.click(await screen.findByRole('option', { name: 'Supplements & Sourcebooks' }))
    expect(onCategory).not.toHaveBeenCalled()
  })

  it('keeps the current category on offer when the shelf’s cannot be loaded', async () => {
    mockGet.mockRejectedValueOnce(new Error('down'))
    const { onCategory } = renderRow({ link: { ...link, category: 'crossover' } })
    await userEvent.click(picker())
    await userEvent.click(await screen.findByRole('option', { name: 'crossover' }))
    // Picking the category it already has changes nothing.
    expect(onCategory).not.toHaveBeenCalled()
    expect(screen.queryAllByRole('option')).toEqual([])
    // A failed load is tried again the next time the picker is focused.
    await userEvent.click(picker())
    await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2))
    expect(await screen.findByRole('option', { name: 'Supplements & Sourcebooks' })).toBeTruthy()
  })

  it('keeps the current category when Enter is pressed before typing', async () => {
    const { onCategory } = renderRow({ link: { ...link, category: 'crossover' } })
    await userEvent.click(picker())
    await waitFor(() => expect(mockGet).toHaveBeenCalled())
    await userEvent.keyboard('{Enter}')
    expect(onCategory).not.toHaveBeenCalled()
    expect(picker().value).toBe('crossover')
  })

  it('offers the wargame built-ins on a wargame shelf', async () => {
    renderRow({ link: { ...link, game_type: 'wargame' } })
    await userEvent.click(picker())
    expect(await screen.findByRole('option', { name: 'Army Books' })).toBeTruthy()
  })

  it('removes the link', async () => {
    const { onRemove } = renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'bookLinks.remove:Pathfinder' }))
    expect(onRemove).toHaveBeenCalled()
  })
})
