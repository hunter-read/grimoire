// The detail view's side of picks: following up on_pick rules, asking for
// choices, and resetting a derived value. The sheet is stubbed so these test
// the wiring rather than the picker; the planner has its own tests.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CharacterDetailView from './CharacterDetailView'
import { setAccessToken } from '../api/accessToken'
import { clearAllDrafts } from '../utils/noteDrafts'

const mockGet = vi.fn()
const mockGetSchema = vi.fn()
const mockUpdate = vi.fn()
const mockResolve = vi.fn()
const route = { id: 'c1' }

vi.mock('../api', () => ({
  campaigns: { list: () => Promise.resolve([]) },
  characters: {
    get: (...a: unknown[]) => mockGet(...a),
    getSchema: (...a: unknown[]) => mockGetSchema(...a),
    update: (...a: unknown[]) => mockUpdate(...a),
    portraitUrl: (id: string) => `/api/characters/${id}/portrait`,
  },
  content: { resolve: (...a: unknown[]) => mockResolve(...a) },
}))

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return { ...actual, useNavigate: () => vi.fn(), useParams: () => ({ characterId: route.id }) }
})

const ACOLYTE = {
  name: 'Acolyte',
  skill_proficiencies: ['Insight'],
  feat_id: 'magic-initiate',
  feat: 'Magic Initiate (Cleric)',
}
const WIZARD = { name: 'Wizard', skill_choices: 1, skill_options: ['Arcana', 'History'] }

// A stand-in sheet: buttons that make the calls the real one would.
vi.mock('../components/characters/CharacterSheet', () => ({
  default: ({
    data,
    onChange,
    onReset,
    onOverride,
    entries,
    readOnly,
  }: {
    data: { skills?: string[] }
    onChange: (field: string, value: unknown, pick?: { entry: unknown }) => void
    onReset: (field: string) => void
    onOverride: (field: string, value: unknown) => void
    entries: Record<string, unknown>
    readOnly?: boolean
  }) => (
    <div>
      <span data-testid="read-only">{String(!!readOnly)}</span>
      <button onClick={() => onOverride('armor_class', 19)}>override ac</button>
      <button onClick={() => onOverride('armor_class', undefined)}>reset ac</button>
      <span data-testid="skills">{(data.skills || []).join(',')}</span>
      <span data-testid="entries">{Object.keys(entries).join(',')}</span>
      <button onClick={() => onChange('background', { _ref: 'acolyte' }, { entry: ACOLYTE })}>
        pick acolyte
      </button>
      <button onClick={() => onChange('background', null, { entry: null })}>
        clear background
      </button>
      <button onClick={() => onChange('background', { _ref: 'acolyte' })}>
        pick without entry
      </button>
      <button onClick={() => onChange('klass', { _ref: 'wizard' }, { entry: WIZARD })}>
        pick wizard
      </button>
      <button onClick={() => onChange('speed', 40)}>type speed</button>
      <button onClick={() => onReset('speed')}>reset speed</button>
    </div>
  ),
}))

const DOCUMENT = {
  id: 'demo',
  fields: {
    klass: {
      type: 'content_ref',
      content_type: 'class',
      label: 'Class',
      on_pick: [{ choose: 'skills', count: 'skill_choices', from: 'skill_options' }],
    },
    background: {
      type: 'content_ref',
      content_type: 'background',
      on_pick: [
        { grant: 'skills', from: 'skill_proficiencies' },
        { grant: 'feats', ref: 'feat_id', name: 'feat' },
      ],
    },
    skills: { type: 'multiselect', options: ['Arcana', 'History', 'Insight'] },
    feats: { type: 'content_list', content_type: 'feat' },
    speed: { type: 'number', default: 30, default_from: "ref(species, 'speed')" },
  },
}

let stored: Record<string, unknown>
beforeEach(() => {
  vi.clearAllMocks()
  route.id = 'c1'
  stored = { speed: 35 }
  mockGet.mockResolvedValue({ id: 'c1', name: 'Vex', schema_ref: 'demo', data: stored })
  mockGetSchema.mockResolvedValue({ document: DOCUMENT })
  mockResolve.mockImplementation(async (schema, ids) => ({
    entries: Object.fromEntries(
      ids.map((id: string) => [
        id,
        id === 'acolyte'
          ? { entry_id: id, name: 'Acolyte', data: ACOLYTE, missing: false }
          : { entry_id: id, content_type: 'feat', source: 'srd', missing: false },
      ])
    ),
  }))
  // The server merges and removes, as the real one does.
  mockUpdate.mockImplementation(async (id, body) => {
    stored = { ...stored, ...(body.data || {}) }
    for (const name of body.unset || []) delete stored[name]
    return { id: 'c1', name: 'Vex', schema_ref: 'demo', data: stored }
  })
})

const renderView = async () => {
  render(
    <MemoryRouter>
      <CharacterDetailView />
    </MemoryRouter>
  )
  await screen.findByText('pick acolyte')
}

const lastSaved = () => mockUpdate.mock.calls.at(-1)![1]

describe('CharacterDetailView — picks', () => {
  it('saves what a pick grants alongside the pick', async () => {
    await renderView()
    await userEvent.click(screen.getByText('pick acolyte'))
    await waitFor(() => expect(mockUpdate).toHaveBeenCalled())
    const body = lastSaved()
    expect(body.data.background).toEqual({ _ref: 'acolyte' })
    expect(body.data.skills).toEqual(['Insight'])
    // In the catalog, so granted as a reference.
    expect(body.data.feats).toEqual([{ _ref: 'magic-initiate', _source: 'srd' }])
    expect(body.data._granted.background.skills).toEqual(['Insight'])
  })

  it('starts a granted entry against the sheet with the entry just picked', async () => {
    const feats = {
      ...DOCUMENT.fields.feats,
      per_entry_fields: { origin: { type: 'text', default_from: "ref(background, 'name')" } },
    }
    mockGetSchema.mockResolvedValue({
      document: { ...DOCUMENT, fields: { ...DOCUMENT.fields, feats } },
    })
    await renderView()
    await userEvent.click(screen.getByText('pick acolyte'))
    await waitFor(() => expect(lastSaved()?.data.feats).toBeDefined())
    expect(lastSaved().data.feats).toEqual([
      { _ref: 'magic-initiate', _source: 'srd', _per: { origin: 'Acolyte' } },
    ])
  })

  it('shows the picked entry straight away, before the save returns', async () => {
    await renderView()
    await userEvent.click(screen.getByText('pick acolyte'))
    expect(screen.getByTestId('entries')).toHaveTextContent('acolyte')
  })

  it('takes the grants back when the pick is cleared', async () => {
    await renderView()
    await userEvent.click(screen.getByText('pick acolyte'))
    await waitFor(() => expect(screen.getByTestId('skills')).toHaveTextContent('Insight'))
    await userEvent.click(screen.getByText('clear background'))
    await waitFor(() => expect(lastSaved().data.skills).toEqual([]))
  })

  it('looks the entry up when the picker did not hand it over', async () => {
    await renderView()
    await userEvent.click(screen.getByText('pick without entry'))
    await waitFor(() => expect(lastSaved().data.skills).toEqual(['Insight']))
    expect(mockResolve).toHaveBeenCalledWith('demo', ['acolyte'])
  })

  it('asks for a choice the pick offers, and records the answer', async () => {
    await renderView()
    await userEvent.click(screen.getByText('pick wizard'))
    expect(await screen.findByRole('dialog', { name: 'Choose 1' })).toBeInTheDocument()
    expect(screen.getByText('From Class')).toBeInTheDocument()

    await userEvent.click(screen.getByLabelText('Arcana'))
    await userEvent.click(screen.getByText('Add'))

    await waitFor(() => expect(lastSaved().data.skills).toEqual(['Arcana']))
    expect(lastSaved().data._granted.klass.skills).toEqual(['Arcana'])
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('lets a choice be put off', async () => {
    await renderView()
    await userEvent.click(screen.getByText('pick wizard'))
    await userEvent.click(await screen.findByText('Choose later'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('CharacterDetailView — resetting a derived value', () => {
  it('asks the server to forget the value', async () => {
    await renderView()
    await userEvent.click(screen.getByText('reset speed'))
    await waitFor(() => expect(lastSaved().unset).toEqual(['speed']))
    expect(stored.speed).toBeUndefined()
  })

  it('a later edit cancels a reset still waiting to be saved', async () => {
    await renderView()
    await userEvent.click(screen.getByText('reset speed'))
    await userEvent.click(screen.getByText('type speed'))
    await waitFor(() => expect(mockUpdate).toHaveBeenCalled())
    const body = lastSaved()
    expect(body.data.speed).toBe(40)
    expect(body.unset).toBeUndefined()
  })
})

describe('CharacterDetailView — overrides and read-only', () => {
  it('saves an override of a calculated value as a whole map', async () => {
    await renderView()
    await userEvent.click(screen.getByText('override ac'))
    await waitFor(() => expect(lastSaved().data._overrides).toEqual({ armor_class: 19 }))
  })

  it('removes an override to reset it', async () => {
    stored = { _overrides: { armor_class: 19, initiative: 3 } }
    mockGet.mockResolvedValue({ id: 'c1', name: 'Vex', schema_ref: 'demo', data: stored })
    await renderView()
    await userEvent.click(screen.getByText('reset ac'))
    await waitFor(() => expect(lastSaved().data._overrides).toEqual({ initiative: 3 }))
  })

  it("draws a party member's sheet read-only", async () => {
    mockGet.mockResolvedValue({ id: 'c1', name: 'Vex', schema_ref: 'demo', data: {}, owned: false })
    await renderView()
    expect(screen.getByTestId('read-only')).toHaveTextContent('true')
  })

  it('opens every value in one place', async () => {
    await renderView()
    await userEvent.click(screen.getByLabelText('All values'))
    expect(screen.getByRole('dialog', { name: 'All values' })).toBeInTheDocument()
  })
})

// A pick whose entry is still being looked up when the sheet closes.
describe('CharacterDetailView — a pick worked out after the sheet closed', () => {
  async function pickThenLeave() {
    let answer: () => void = () => {}
    mockResolve.mockImplementationOnce(
      (_schema, ids: string[]) =>
        new Promise((resolve) => {
          answer = () =>
            resolve({
              entries: { [ids[0]]: { entry_id: ids[0], name: 'Acolyte', data: ACOLYTE } },
            })
        })
    )
    const view = render(
      <MemoryRouter>
        <CharacterDetailView />
      </MemoryRouter>
    )
    await screen.findByText('pick acolyte')
    await userEvent.click(screen.getByText('pick without entry'))
    await waitFor(() => expect(mockResolve).toHaveBeenCalled())
    view.unmount()
    // The closing save sends the pick itself.
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(1))
    return () => answer()
  }

  beforeEach(() => setAccessToken('token'))
  afterEach(() => setAccessToken(null))

  it('saves what the pick grants', async () => {
    const answer = await pickThenLeave()
    answer()
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(2))
    expect(lastSaved().data.skills).toEqual(['Insight'])
  })

  it('neither saves nor keeps it once signed out', async () => {
    const answer = await pickThenLeave()
    setAccessToken(null)
    clearAllDrafts()
    answer()
    await new Promise((resolve) => setTimeout(resolve, 700))
    expect(mockUpdate).toHaveBeenCalledTimes(1)
    const kept = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i))
    expect(kept.filter((k) => k?.startsWith('grimoire:character-draft:'))).toEqual([])
  })
})

describe('CharacterDetailView — a pick from a visit the player has left', () => {
  beforeEach(() => setAccessToken('token'))
  afterEach(() => setAccessToken(null))

  it('is dropped when the player comes back to the same character', async () => {
    let answer: () => void = () => {}
    mockResolve.mockImplementationOnce(
      (_schema, ids: string[]) =>
        new Promise((resolve) => {
          answer = () =>
            resolve({ entries: { [ids[0]]: { entry_id: ids[0], name: 'Acolyte', data: ACOLYTE } } })
        })
    )
    const sheets: Record<string, Record<string, unknown>> = {
      c1: { skills: ['Arcana'] },
      c2: { skills: ['History'] },
    }
    mockGet.mockImplementation(async (id: string) => ({
      id,
      name: id,
      schema_ref: 'demo',
      data: sheets[id],
    }))
    const view = () => (
      <MemoryRouter>
        <CharacterDetailView />
      </MemoryRouter>
    )
    const { rerender } = render(view())
    await screen.findByText('pick acolyte')
    await userEvent.click(screen.getByText('pick without entry'))
    await waitFor(() => expect(mockResolve).toHaveBeenCalled())

    route.id = 'c2'
    rerender(view())
    await waitFor(() => expect(screen.getByTestId('skills')).toHaveTextContent('History'))
    route.id = 'c1'
    rerender(view())
    await waitFor(() => expect(screen.getByTestId('skills')).toHaveTextContent('Arcana'))

    answer()
    // Given the time a save would take, nothing of it reaches either sheet.
    await new Promise((resolve) => setTimeout(resolve, 900))
    for (const [, body] of mockUpdate.mock.calls) expect(body.data.skills).toBeUndefined()
    expect(screen.getByTestId('skills')).toHaveTextContent('Arcana')
  })
})
