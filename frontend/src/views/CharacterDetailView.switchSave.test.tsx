import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CharacterDetailView from './CharacterDetailView'
import { setAccessToken } from '../api/accessToken'
import { characterDraftKey } from '../utils/noteDrafts'

// The route keeps the sheet mounted when the player moves from one character
// to another, so a save of the first that answers after the move must not
// land on the second.

const mockGet = vi.fn()
const mockGetSchema = vi.fn()
const mockUpdate = vi.fn()

vi.mock('../api', () => ({
  campaigns: { list: () => Promise.resolve([]) },
  characters: {
    get: (...a: unknown[]) => mockGet(...a),
    getSchema: (...a: unknown[]) => mockGetSchema(...a),
    update: (...a: unknown[]) => mockUpdate(...a),
    portraitUrl: () => '',
    imageUrl: () => '',
  },
}))

let routeId = 'c1'
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return { ...actual, useNavigate: () => vi.fn(), useParams: () => ({ characterId: routeId }) }
})

const DOCUMENT = {
  id: 'dnd-5e',
  name: 'D&D 5e',
  fields: {
    strength: { type: 'number', label: 'Strength', default: 10 },
    notes: { type: 'textarea', label: 'Notes' },
  },
  layout: [{ title: 'Basics', fields: ['strength', 'notes'] }],
}

const base = {
  schema_ref: 'dnd-5e',
  schema_missing: false,
  editable: true,
  updated_at: '2026-12-01T10:00:00',
}
const VEX = { ...base, id: 'c1', name: 'Vex', data: { strength: 16, notes: 'brave' } }
const ORLA = { ...base, id: 'c2', name: 'Orla', data: { strength: 9, notes: 'quiet' } }
// What the server holds, saves included.
let stored: Record<string, typeof VEX>

const saved = (id: string, body: { data?: Record<string, unknown> }) => {
  stored[id] = { ...stored[id], data: { ...stored[id].data, ...(body.data || {}) } }
  return Promise.resolve(stored[id])
}

// A save the test settles by hand, to act while it is still out.
function heldSave() {
  let settle: { resolve: (v: unknown) => void; reject: (e: Error) => void } | null = null
  mockUpdate.mockImplementationOnce(
    (id: string, body: { data?: Record<string, unknown> }) =>
      new Promise((resolve, reject) => {
        settle = { resolve: () => resolve(saved(id, body)), reject }
      })
  )
  return {
    succeed: () => settle!.resolve(undefined),
    fail: (error: Error) => settle!.reject(error),
  }
}

const view = () => (
  <MemoryRouter>
    <CharacterDetailView />
  </MemoryRouter>
)

async function setField(label: string, value: string) {
  const input = await screen.findByLabelText(label)
  await userEvent.clear(input)
  await userEvent.type(input, value)
}

const saveSent = (times: number) =>
  waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(times), { timeout: 3000 })

// Edit Vex, and move to Orla while that save is still out.
async function moveWhileSaving() {
  const save = heldSave()
  const { rerender } = render(view())
  await setField('Strength', '18')
  await saveSent(1)
  expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 18 } })

  routeId = 'c2'
  rerender(view())
  await waitFor(() => expect(screen.getByLabelText('Strength')).toHaveValue(9))
  return { ...save, rerender }
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  setAccessToken('token')
  routeId = 'c1'
  stored = { c1: VEX, c2: ORLA }
  mockGet.mockImplementation((id: string) => Promise.resolve(stored[id]))
  mockGetSchema.mockResolvedValue({ document: DOCUMENT })
  mockUpdate.mockImplementation(saved)
})

afterEach(() => {
  setAccessToken(null)
})

describe("a save of one character that answers on another's sheet", () => {
  it('leaves the sheet now open as it is', async () => {
    const save = await moveWhileSaving()
    save.succeed()
    // Long enough for the answer to be taken in.
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.getByLabelText('Strength')).toHaveValue(9)
    expect(screen.getByLabelText('Notes')).toHaveValue('quiet')
    expect(screen.getByDisplayValue('Orla')).toBeInTheDocument()
    expect(screen.queryByDisplayValue('Vex')).not.toBeInTheDocument()

    // The next edit there saves only what was edited, to the right character.
    await setField('Notes', 'bold')
    await saveSent(2)
    expect(mockUpdate).toHaveBeenLastCalledWith('c2', { data: { notes: 'bold' } })
  })

  it('keeps a failed save for its own character, not the one now open', async () => {
    const save = await moveWhileSaving()
    save.fail(Object.assign(new Error('Server error'), { status: 503 }))
    await waitFor(() =>
      expect(localStorage.getItem(characterDraftKey(undefined, 'c1'))).not.toBeNull()
    )
    expect(screen.queryByText('Server error')).not.toBeInTheDocument()

    await setField('Notes', 'bold')
    await saveSent(2)
    expect(mockUpdate).toHaveBeenLastCalledWith('c2', { data: { notes: 'bold' } })
    expect(localStorage.getItem(characterDraftKey(undefined, 'c2'))).toBeNull()
  })

  it("leaves the open sheet's name alone when a rename answers late", async () => {
    let answer: (v: unknown) => void = () => {}
    mockUpdate.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          answer = resolve
        })
    )
    const { rerender } = render(view())
    const name = await screen.findByLabelText('Name')
    await userEvent.clear(name)
    await userEvent.type(name, 'Vexa')
    await userEvent.tab()
    await saveSent(1)
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { name: 'Vexa' })

    routeId = 'c2'
    rerender(view())
    await waitFor(() => expect(screen.getByLabelText('Strength')).toHaveValue(9))
    answer({ ...VEX, name: 'Vexa' })
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.getByLabelText('Name')).toHaveValue('Orla')
  })

  it("sends the next character's edits to that character, not the one before", async () => {
    const first = heldSave()
    const { rerender } = render(view())
    await setField('Strength', '18')
    await saveSent(1)
    // A second save of Vex waits behind the first.
    await setField('Notes', 'x')
    await new Promise((resolve) => setTimeout(resolve, 700))

    routeId = 'c2'
    rerender(view())
    await waitFor(() => expect(screen.getByLabelText('Strength')).toHaveValue(9))
    await setField('Notes', 'bold')
    first.succeed()
    await saveSent(3)
    expect(mockUpdate.mock.calls).toEqual([
      ['c1', { data: { strength: 18 } }],
      ['c1', { data: { notes: 'x' } }],
      ['c2', { data: { notes: 'bold' } }],
    ])
  })

  it('opens a sheet again with what the visit before saved', async () => {
    const save = await moveWhileSaving()
    // Back to Vex, with the save from the first visit still out: the sheet
    // loads once it has landed, not before.
    routeId = 'c1'
    save.rerender(view())
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByLabelText('Strength')).not.toBeInTheDocument()
    save.succeed()
    await waitFor(() => expect(screen.getByLabelText('Strength')).toHaveValue(18))
  })
})
