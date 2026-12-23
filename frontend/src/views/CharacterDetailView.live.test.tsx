import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import CharacterDetailView from './CharacterDetailView'
import { CLIENT_ID } from '../api/clientId'
import { installLive, sayHello, tell, uninstallLive } from '../test/fakeLive'

const mockGet = vi.fn()
const mockGetSchema = vi.fn()
const mockUpdate = vi.fn()

vi.mock('../api', () => ({
  campaigns: { list: vi.fn(() => Promise.resolve([])) },
  characters: {
    get: (...a: unknown[]) => mockGet(...a),
    getSchema: (...a: unknown[]) => mockGetSchema(...a),
    update: (...a: unknown[]) => mockUpdate(...a),
    portraitUrl: () => '/portrait',
  },
}))
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return { ...actual, useParams: () => ({ characterId: 'c1' }) }
})

const DOCUMENT = {
  id: 'demo',
  name: 'Demo',
  fields: {
    hp: { type: 'number', label: 'Hit Points' },
    stress: { type: 'number', label: 'Stress' },
  },
  layout: [{ title: 'Basics', fields: ['hp', 'stress'] }],
}
const character = (data: Record<string, unknown>, extra = {}) => ({
  id: 'c1',
  name: 'Vex',
  schema_ref: 'demo',
  schema_missing: false,
  data,
  computed: {},
  owned: true,
  editable: true,
  ...extra,
})

const changed = { type: 'character.updated', id: 'c1', campaign_id: 'camp' } as const
const field = (label: string) => screen.getByLabelText(label)

async function open() {
  render(
    <MemoryRouter>
      <CharacterDetailView />
    </MemoryRouter>
  )
  await screen.findByLabelText('Hit Points')
  sayHello()
  mockGet.mockClear()
}

beforeEach(() => {
  vi.clearAllMocks()
  mockGet.mockResolvedValue(character({ hp: 10, stress: 0 }))
  mockGetSchema.mockResolvedValue({ document: DOCUMENT })
  installLive()
})
afterEach(uninstallLive)

describe('a character sheet open in two places', () => {
  it('shows what was changed in the other', async () => {
    await open()
    mockGet.mockResolvedValue(character({ hp: 4, stress: 1 }, { name: 'Vex the Bold' }))
    tell(changed)
    await waitFor(() => expect(field('Hit Points')).toHaveValue(4))
    expect(field('Stress')).toHaveValue(1)
    expect(field('Name')).toHaveValue('Vex the Bold')
    expect(mockUpdate).not.toHaveBeenCalled()
  })

  it('keeps an edit here that is still to be saved, and saves it', async () => {
    await open()
    // Held back, so the refresh is certain to land before the save.
    let answer!: (value: unknown) => void
    mockGet.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    tell(changed)
    await waitFor(() => expect(mockGet).toHaveBeenCalled())
    fireEvent.change(field('Hit Points'), { target: { value: '7' } })
    await act(async () => answer(character({ hp: 4, stress: 1 })))
    expect(field('Stress')).toHaveValue(1)
    expect(field('Hit Points')).toHaveValue(7)

    mockUpdate.mockResolvedValue(character({ hp: 7, stress: 1 }))
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith('c1', { data: { hp: 7 } }))
  })

  it('does not load again for its own saves, or for another character', async () => {
    await open()
    tell({ ...changed, origin: CLIENT_ID }, { ...changed, id: 'c2' })
    await act(() => new Promise<void>((resolve) => setTimeout(resolve, 400)))
    expect(mockGet).not.toHaveBeenCalled()
  })

  it('stays as it is when the character can no longer be read', async () => {
    await open()
    mockGet.mockRejectedValue(Object.assign(new Error('Not found'), { status: 404 }))
    tell({ type: 'character.removed', id: 'c1', campaign_id: 'camp' })
    await waitFor(() => expect(mockGet).toHaveBeenCalled())
    expect(field('Hit Points')).toHaveValue(10)
    expect(screen.queryByText('Not found')).toBeNull()
  })
})
