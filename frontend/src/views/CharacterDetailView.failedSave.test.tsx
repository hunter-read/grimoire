import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CharacterDetailView from './CharacterDetailView'
import { characterDraftKey } from '../utils/noteDrafts'
import { setAccessToken } from '../api/accessToken'

// A save that fails while the sheet is still open puts its edits back, so the
// next save sends them again, or the sheet keeps them as a draft when it
// closes. Edits the server refused are not sent again: they would only fail
// again and hold up everything after them.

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

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return { ...actual, useNavigate: () => vi.fn(), useParams: () => ({ characterId: 'c1' }) }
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

const CHARACTER = {
  id: 'c1',
  name: 'Vex',
  schema_ref: 'dnd-5e',
  schema_missing: false,
  editable: true,
  updated_at: '2026-12-01T10:00:00',
  data: { strength: 16, notes: 'brave' },
}

const KEY = characterDraftKey(undefined, 'c1')

const saved = (_id: string, body: { data?: Record<string, unknown> }) =>
  Promise.resolve({ ...CHARACTER, data: { ...CHARACTER.data, ...(body.data || {}) } })

const refused = (status: number) => Object.assign(new Error('Refused'), { status })

// A save the test settles by hand, to act while it is still out.
function heldSave() {
  let fail: (error: Error) => void = () => {}
  mockUpdate.mockImplementationOnce(
    () =>
      new Promise((_resolve, reject) => {
        fail = reject
      })
  )
  return { fail: (error: Error) => fail(error) }
}

const renderView = () =>
  render(
    <MemoryRouter>
      <CharacterDetailView />
    </MemoryRouter>
  )

async function setField(label: string, value: string) {
  const input = await screen.findByLabelText(label)
  await userEvent.clear(input)
  await userEvent.type(input, value)
}

// The debounce runs out and the save goes out.
const saveSent = (times: number) =>
  waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(times), { timeout: 3000 })

// Signed in: the sheet saves nothing as it closes without a token.
beforeEach(() => setAccessToken('token'))
afterEach(() => setAccessToken(null))

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  mockGet.mockResolvedValue(CHARACTER)
  mockGetSchema.mockResolvedValue({ document: DOCUMENT })
  mockUpdate.mockImplementation(saved)
})

describe('a save that fails while the sheet is open', () => {
  it('is sent again with the next edit', async () => {
    mockUpdate.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    renderView()
    await setField('Strength', '18')
    await saveSent(1)
    expect(await screen.findByText('Failed to fetch')).toBeInTheDocument()

    await setField('Notes', 'bold')
    await saveSent(2)
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 18, notes: 'bold' } })
    await waitFor(() => expect(screen.queryByText('Failed to fetch')).not.toBeInTheDocument())
  })

  it('is sent again, for a server error, when the sheet closes', async () => {
    mockUpdate.mockRejectedValueOnce(refused(503))
    const view = renderView()
    await setField('Strength', '18')
    await saveSent(1)
    expect(await screen.findByText('Refused')).toBeInTheDocument()

    view.unmount()
    await saveSent(2)
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 18 } })
  })

  it('is kept as a draft when the sheet closes before a save gets through', async () => {
    mockUpdate.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = renderView()
    await setField('Strength', '18')
    await saveSent(1)
    await screen.findByText('Failed to fetch')

    view.unmount()
    await waitFor(() => expect(localStorage.getItem(KEY)).not.toBeNull())
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({ data: { strength: 18 } })
  })

  it('keeps an edit made while it was out over the one that failed', async () => {
    const first = heldSave()
    renderView()
    await setField('Strength', '18')
    await saveSent(1)

    await setField('Strength', '19')
    first.fail(new TypeError('Failed to fetch'))
    await saveSent(2)
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 19 } })
  })

  it('is not sent again when the server refused it', async () => {
    mockUpdate.mockRejectedValueOnce(refused(422))
    renderView()
    await setField('Strength', '18')
    await saveSent(1)
    expect(await screen.findByText('Refused')).toBeInTheDocument()

    await setField('Notes', 'bold')
    await saveSent(2)
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { notes: 'bold' } })
  })
})

describe('a save that fails after the sheet closed', () => {
  it('keeps its edits as a draft, to offer back on the next open', async () => {
    const first = heldSave()
    const view = renderView()
    await setField('Strength', '18')
    await saveSent(1)

    view.unmount()
    first.fail(refused(500))
    await waitFor(() => expect(localStorage.getItem(KEY)).not.toBeNull())
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({
      data: { strength: 18 },
      updatedAt: CHARACTER.updated_at,
    })
    // Nothing was left to send as the sheet closed.
    expect(mockUpdate).toHaveBeenCalledTimes(1)

    renderView()
    expect(await screen.findByText('Not saved: Strength')).toBeInTheDocument()
  })
})
