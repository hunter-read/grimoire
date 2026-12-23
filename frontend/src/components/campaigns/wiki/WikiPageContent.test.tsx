import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../../api', () => ({
  campaigns: { getWikiPage: vi.fn() },
}))
// The map and the markdown have their own tests; here they only need to hand
// back the callbacks this pane wires up.
vi.mock('../wikiMap/WikiMapView', () => ({
  default: ({
    onPageChanged,
    onPagesChanged,
  }: {
    onPageChanged: () => void
    onPagesChanged: () => void
  }) => (
    <div>
      <input aria-label="work on the map" />
      <button onClick={onPageChanged}>map changed</button>
      <button onClick={onPagesChanged}>pin added</button>
    </div>
  ),
}))
vi.mock('../WikiMarkdown', () => ({
  default: ({ body }: { body: string }) => <div>{body}</div>,
}))

import { campaigns, type Schema } from '../../../api'
import WikiPageContent from './WikiPageContent'

const getWikiPage = campaigns.getWikiPage as unknown as Mock

const mapPage = {
  id: 'm1',
  title: 'Realm',
  page_type: 'map',
  body: '',
  can_edit: false,
  backlinks: [
    { id: 'p2', title: 'Keep', via_pin: true },
    { id: 'p3', title: 'Lore', via_pin: false },
  ],
} as unknown as Schema<'WikiPageDetailOut'>

function setup() {
  const setPage = vi.fn()
  const loadList = vi.fn()
  const view = (page = mapPage) => (
    <MemoryRouter>
      <WikiPageContent
        campaignId="c1"
        isOwner
        isGroup
        userId="u1"
        page={page}
        setPage={setPage}
        pages={[]}
        noteHref={(id) => `/n/${id}`}
        loadList={loadList}
        openPage={vi.fn()}
        onEdit={vi.fn()}
      />
    </MemoryRouter>
  )
  const { rerender } = render(view())
  return { setPage, loadList, show: (page: typeof mapPage) => rerender(view(page)) }
}

describe('WikiPageContent', () => {
  beforeEach(() => vi.clearAllMocks())

  it('reloads the map page and the list when the map changes them', async () => {
    const reloaded = { ...mapPage, title: 'Realm 2' }
    getWikiPage.mockResolvedValue(reloaded)
    const { setPage, loadList } = setup()
    fireEvent.click(screen.getByText('map changed'))
    await waitFor(() => expect(setPage).toHaveBeenCalled())
    const change = setPage.mock.calls[0][0]
    expect(change(mapPage)).toBe(reloaded)
    // Unless another page has been opened since.
    const other = { ...mapPage, id: 'm2' }
    expect(change(other)).toBe(other)
    expect(getWikiPage).toHaveBeenCalledWith('c1', 'm1')
    fireEvent.click(screen.getByText('pin added'))
    expect(loadList).toHaveBeenCalledWith('m1')
  })

  it('starts each map page afresh', () => {
    const { show } = setup()
    const work = () => screen.getByLabelText<HTMLInputElement>('work on the map')
    fireEvent.change(work(), { target: { value: 'half done' } })
    show({ ...mapPage, title: 'Renamed' })
    expect(work().value).toBe('half done')
    show({ ...mapPage, id: 'm2' })
    expect(work().value).toBe('')
  })

  it('leaves out the empty description of a map page and lists its backlinks', () => {
    setup()
    expect(screen.queryByRole('link', { name: /Lore/ })).toHaveAttribute('href', '/n/p3')
    expect(screen.getAllByRole('link')).toHaveLength(2)
  })
})
