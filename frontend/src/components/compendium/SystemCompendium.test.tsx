import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  MemoryRouter,
  Route,
  Routes,
  useNavigate,
  useParams,
  useSearchParams,
} from 'react-router-dom'
import SystemCompendium from './SystemCompendium'
import { CONDITION_TYPE, PACK, SPELL_TYPE, entry, summary } from '../../test/compendiumFixtures'

const mockSearch = vi.fn()
const mockBrowse = vi.fn()
const mockEntry = vi.fn()
vi.mock('../../api', () => ({
  compendium: {
    searchSystem: (...a: unknown[]) => mockSearch(...a),
    browse: (...a: unknown[]) => mockBrowse(...a),
    entry: (...a: unknown[]) => mockEntry(...a),
    related: () => Promise.resolve({ groups: [] }),
  },
}))

type Props = Partial<Parameters<typeof SystemCompendium>[0]>

const renderIt = (props: Props = {}) =>
  render(
    <MemoryRouter>
      <SystemCompendium systemId="s1" gameType="ttrpg" summary={summary()} {...props} />
    </MemoryRouter>
  )

beforeEach(() => {
  mockSearch.mockReset()
  mockBrowse.mockReset()
  mockEntry.mockReset()
  sessionStorage.clear()
})

describe('SystemCompendium', () => {
  it('lists each content type with its count, linked to its page', () => {
    renderIt()
    const nav = screen.getByRole('navigation', { name: 'Content types' })
    const spells = screen.getByRole('link', { name: /Spells/ })
    expect(nav).toContainElement(spells)
    expect(spells).toHaveAttribute('href', '/library/system/s1/compendium/spell')
    expect(spells).toHaveTextContent('2')
    expect(screen.getByText(/Pick a content type/)).toBeInTheDocument()
  })

  it('lists the packs and their licenses', () => {
    renderIt()
    expect(screen.getByText('Demo SRD')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /CC-BY-4.0/ })).toHaveAttribute(
      'href',
      'https://creativecommons.org/licenses/by/4.0/'
    )
  })

  it('marks the open type and shows its list', async () => {
    mockBrowse.mockResolvedValue({
      content_type: SPELL_TYPE,
      entries: [entry()],
      total: 1,
      page: 1,
      page_size: 50,
      filters_available: {},
    })
    renderIt({ contentType: 'spell' })
    expect(screen.getByRole('link', { name: /Spells/ })).toHaveAttribute('aria-current', 'page')
    expect(await screen.findByRole('link', { name: /Fireball/ })).toBeInTheDocument()
  })

  it('says which pack an entry is from only when several are linked', async () => {
    const browse = {
      content_type: SPELL_TYPE,
      entries: [entry()],
      total: 1,
      page: 1,
      page_size: 50,
      filters_available: {},
    }
    mockBrowse.mockResolvedValue(browse)
    const { unmount } = renderIt({ contentType: 'spell' })
    expect(await screen.findByRole('link', { name: /Fireball/ })).not.toHaveTextContent('Demo SRD')
    unmount()

    const other = { ...PACK, pack_id: 'other', name: 'Other pack' }
    renderIt({ contentType: 'spell', summary: summary({ packs: [PACK, other] }) })
    expect(await screen.findByRole('link', { name: /Fireball/ })).toHaveTextContent(
      'Evocation 3 · Demo SRD'
    )
  })

  it('closes an entry with its own credits rather than the list of packs', async () => {
    mockEntry.mockResolvedValue({
      ...entry(),
      type_definition: SPELL_TYPE,
      credits: [
        { name: 'Demo SRD', license: 'ORC', license_url: '', attribution: 'The Demo SRD notice.' },
      ],
    })
    const other = { ...PACK, pack_id: 'other', name: 'Other pack' }
    renderIt({
      contentType: 'spell',
      entryId: 'fireball',
      summary: summary({ packs: [PACK, other] }),
    })
    expect(await screen.findByText('The Demo SRD notice.')).toBeInTheDocument()
    expect(screen.queryByText('Other pack')).toBeNull()

    // Searching from an entry shows a list again, and with it the packs.
    mockSearch.mockResolvedValue({
      results: [{ ...entry({ name: 'Prone' }), type_label: 'Condition', systems: [] }],
    })
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search the compendium' }), 'pro')
    expect(await screen.findByText('Other pack')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Prone/ })).toHaveTextContent('· Demo SRD')
    expect(screen.queryByText('The Demo SRD notice.')).toBeNull()
  })

  it('opens an entry on its own URL', async () => {
    mockEntry.mockResolvedValue({ ...entry(), type_definition: SPELL_TYPE })
    renderIt({ contentType: 'spell', entryId: 'fireball', origin: 'demo-srd' })
    expect(await screen.findByRole('heading', { name: 'Fireball' })).toBeInTheDocument()
    expect(mockEntry).toHaveBeenCalledWith('s1', 'spell', 'fireball', 'demo-srd')
  })

  it('searches every type at once', async () => {
    mockSearch.mockResolvedValue({
      results: [
        {
          ...entry({ entry_id: 'prone', name: 'Prone', content_type: 'condition' }),
          type_label: 'Condition',
          systems: [{ id: 's1', name: 'Demo' }],
        },
      ],
    })
    renderIt()
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search the compendium' }), 'pro')
    expect(await screen.findByRole('link', { name: /Prone/ })).toHaveAttribute(
      'href',
      '/library/system/s1/compendium/condition/prone?origin=demo-srd'
    )
    expect(screen.getByRole('status')).toHaveTextContent('1 result')
    expect(mockSearch).toHaveBeenCalledWith('s1', 'pro')
    await userEvent.click(screen.getByRole('button', { name: 'Clear search' }))
    await waitFor(() => expect(screen.queryByRole('link', { name: /Prone/ })).toBeNull())
  })

  it('says a failed search found nothing', async () => {
    mockSearch.mockRejectedValue(new Error('offline'))
    renderIt()
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search the compendium' }), 'xy')
    expect(await screen.findByText('0 results')).toBeInTheDocument()
  })

  it('tells an editor how to fill an empty compendium', () => {
    renderIt({ summary: summary({ content_types: [], packs: [], can_edit: true }) })
    expect(screen.getByText(/Link a content pack to it from Edit/)).toBeInTheDocument()
    expect(screen.queryByRole('searchbox')).toBeNull()
  })

  it('tells a reader it is empty', () => {
    renderIt({ summary: summary({ content_types: [], packs: [] }) })
    expect(screen.getByText("Nothing is in this system's compendium yet.")).toBeInTheDocument()
  })

  it('links a type in the armory under the armory', () => {
    renderIt({ gameType: 'wargame', summary: summary({ content_types: [CONDITION_TYPE] }) })
    expect(screen.getByRole('link', { name: /Conditions/ })).toHaveAttribute(
      'href',
      '/armory/system/s1/compendium/condition'
    )
  })
})

describe('scrolling to what was opened (issue #1050)', () => {
  let go: ReturnType<typeof useNavigate>
  function Page() {
    const { contentType, entryId } = useParams()
    const [params] = useSearchParams()
    go = useNavigate()
    return (
      <SystemCompendium
        systemId="s1"
        gameType="ttrpg"
        summary={summary()}
        contentType={contentType}
        entryId={entryId}
        origin={params.get('origin')}
      />
    )
  }

  function Search() {
    go = useNavigate()
    return null
  }

  const scrollIntoView = vi.fn()
  // jsdom has no layout: place everything at one offset from the top.
  const placeAt = (top: number) =>
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({ top } as DOMRect)

  const open = (path: string) => act(async () => void (await go(path)))
  const renderAt = (path: string) =>
    render(
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/search" element={<Search />} />
          <Route path="/c/:contentType?/:entryId?" element={<Page />} />
        </Routes>
      </MemoryRouter>
    )

  beforeEach(() => {
    scrollIntoView.mockReset()
    Element.prototype.scrollIntoView = scrollIntoView
    mockBrowse.mockReturnValue(new Promise(() => {}))
    mockEntry.mockReturnValue(new Promise(() => {}))
  })

  afterEach(() => {
    vi.restoreAllMocks()
    Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
  })

  it('leaves a page loaded by its address alone', () => {
    placeAt(-900)
    renderAt('/c/spell/fireball')
    expect(scrollIntoView).not.toHaveBeenCalled()
  })

  it.each([
    ['above the window', -900],
    ['below the fold', 5000],
  ])('shows an entry opened %s', async (_where, top) => {
    placeAt(top)
    renderAt('/c/spell')
    await open('/c/spell/fireball')
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
    expect(scrollIntoView).toHaveBeenCalledWith({ block: 'start' })
  })

  it('stays put when the content is already in view', async () => {
    placeAt(100)
    renderAt('/c/spell')
    await open('/c/spell/fireball')
    expect(scrollIntoView).not.toHaveBeenCalled()
  })

  it('shows an entry opened from another page', async () => {
    placeAt(900)
    renderAt('/search')
    await open('/c/spell/fireball')
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
  })

  it('shows the same entry opened from another pack', async () => {
    placeAt(-900)
    renderAt('/c/spell/fireball?origin=a')
    await open('/c/spell/fireball?origin=b')
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
  })

  it('leaves going back where it was', async () => {
    placeAt(-900)
    renderAt('/c/spell')
    await open('/c/spell/fireball')
    scrollIntoView.mockClear()
    await act(async () => void (await go(-1)))
    expect(scrollIntoView).not.toHaveBeenCalled()
  })

  it('leaves the overview where it is', async () => {
    placeAt(-900)
    renderAt('/c/spell')
    await open('/c')
    expect(scrollIntoView).not.toHaveBeenCalled()
  })

  // Without it a spinner leaves the page too short to stay scrolled to the entry.
  it('keeps the content a screen tall while something is open', async () => {
    renderAt('/c/spell/fireball')
    const column = () => document.querySelector<HTMLElement>('[style*="scroll-margin"]')!
    expect(column().style.minHeight).toContain('100vh')
    await open('/c')
    expect(column().style.minHeight).toBe('')
  })
})
