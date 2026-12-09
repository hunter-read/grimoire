import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CharacterDetailView from './CharacterDetailView'
import { setAccessToken } from '../api/accessToken'
import { characterDraftKey } from '../utils/noteDrafts'

// A sheet's last edits are saved as it closes. When that save fails nothing on
// screen can say so, so the edits are kept in the browser and offered back the
// next time the sheet opens.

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

// No signed-in user in these tests, so the key has no user id.
const KEY = characterDraftKey(undefined, 'c1')

const renderView = () =>
  render(
    <MemoryRouter>
      <CharacterDetailView />
    </MemoryRouter>
  )

// Type into Strength and leave before the save's debounce runs out.
async function editAndLeave(value: string) {
  const view = renderView()
  const input = await screen.findByLabelText('Strength')
  await userEvent.clear(input)
  await userEvent.type(input, value)
  view.unmount()
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  setAccessToken('token')
  mockGet.mockResolvedValue(CHARACTER)
  mockGetSchema.mockResolvedValue({ document: DOCUMENT })
  mockUpdate.mockImplementation((_id, body) =>
    Promise.resolve({ ...CHARACTER, data: { ...CHARACTER.data, ...(body.data || {}) } })
  )
})

afterEach(() => {
  setAccessToken(null)
})

describe('leaving a sheet with an edit still to save', () => {
  it('sends the same shape of request an ordinary save does', async () => {
    await editAndLeave('18')
    await waitFor(() => expect(mockUpdate).toHaveBeenCalled())
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 18 } })
    expect(localStorage.getItem(KEY)).toBeNull()
  })

  it('keeps the edit when the save fails, and offers it back on the next open', async () => {
    mockUpdate.mockRejectedValue(new Error('offline'))
    await editAndLeave('18')
    await waitFor(() => expect(localStorage.getItem(KEY)).not.toBeNull())
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({
      data: { strength: 18 },
      unset: [],
      updatedAt: '2026-12-01T10:00:00',
    })

    mockUpdate.mockImplementation((_id, body) =>
      Promise.resolve({ ...CHARACTER, data: { ...CHARACTER.data, ...(body.data || {}) } })
    )
    renderView()
    expect(
      await screen.findByText("Some changes to this sheet weren't saved when you last left it.")
    ).toBeInTheDocument()
    expect(screen.getByText('Not saved: Strength')).toBeInTheDocument()
    expect(screen.queryByText(/has been saved since/)).not.toBeInTheDocument()
    // The sheet shows what the server holds until the player chooses.
    expect(screen.getByLabelText('Strength')).toHaveValue(16)

    await userEvent.click(screen.getByRole('button', { name: 'Restore changes' }))
    expect(screen.getByLabelText('Strength')).toHaveValue(18)
    expect(screen.queryByText(/weren't saved/)).not.toBeInTheDocument()
    expect(localStorage.getItem(KEY)).toBeNull()
    await waitFor(
      () => expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 18 } }),
      { timeout: 3000 }
    )
  })

  it('lets a kept edit go', async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify({ data: { strength: 18 }, unset: [], savedAt: 0, updatedAt: 'older' })
    )
    renderView()
    // Saved somewhere since the edit was made.
    expect(await screen.findByText(/has been saved since/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Discard' }))
    expect(screen.queryByText(/weren't saved/)).not.toBeInTheDocument()
    expect(localStorage.getItem(KEY)).toBeNull()
    expect(screen.getByLabelText('Strength')).toHaveValue(16)
    await new Promise((resolve) => setTimeout(resolve, 700))
    expect(mockUpdate).not.toHaveBeenCalled()
  })

  it('hands a field back to its automatic value when that is what failed', async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify({ data: {}, unset: ['notes'], savedAt: 0, updatedAt: CHARACTER.updated_at })
    )
    renderView()
    expect(await screen.findByText('Not saved: Notes')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Restore changes' }))
    await waitFor(
      () => expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: {}, unset: ['notes'] }),
      { timeout: 3000 }
    )
  })

  it('drops a kept edit the sheet already has', async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify({ data: { strength: 16 }, unset: [], savedAt: 0, updatedAt: null })
    )
    renderView()
    await screen.findByLabelText('Strength')
    expect(screen.queryByText(/weren't saved/)).not.toBeInTheDocument()
    expect(localStorage.getItem(KEY)).toBeNull()
  })

  it('does not offer edits to someone who can only read the sheet', async () => {
    mockGet.mockResolvedValue({ ...CHARACTER, editable: false, owned: false })
    localStorage.setItem(
      KEY,
      JSON.stringify({ data: { strength: 18 }, unset: [], savedAt: 0, updatedAt: null })
    )
    renderView()
    await screen.findByText('Strength')
    expect(screen.queryByText(/weren't saved/)).not.toBeInTheDocument()
  })
})

describe('leaving a sheet once the session has run out', () => {
  // A refused refresh drops the token without signing out.
  async function editThenLoseToken() {
    const view = renderView()
    const input = await screen.findByLabelText('Strength')
    await userEvent.clear(input)
    await userEvent.type(input, '18')
    setAccessToken(null)
    return view
  }

  it('keeps the edit, without trying to send it', async () => {
    const view = await editThenLoseToken()
    view.unmount()
    await waitFor(() => expect(localStorage.getItem(KEY)).not.toBeNull())
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({ data: { strength: 18 } })
    expect(mockUpdate).not.toHaveBeenCalled()
  })

  it('keeps nothing once another tab has signed out', async () => {
    const view = await editThenLoseToken()
    // All another tab's sign-out leaves in this one.
    localStorage.setItem('grimoire:drafts-forgotten', 'signed out elsewhere')
    view.unmount()
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(localStorage.getItem(KEY)).toBeNull()
    expect(mockUpdate).not.toHaveBeenCalled()
  })
})

describe('leaving a sheet after another tab signed out', () => {
  // The other tab may have signed back in as the same user: this tab's token
  // still saves, but nothing is left in the browser if that fails.
  async function editThenSignOutElsewhere() {
    const view = renderView()
    const input = await screen.findByLabelText('Strength')
    await userEvent.clear(input)
    await userEvent.type(input, '18')
    localStorage.setItem('grimoire:drafts-forgotten', 'signed out elsewhere')
    view.unmount()
  }

  it('still saves the edit with the token this tab holds', async () => {
    await editThenSignOutElsewhere()
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(1))
    expect(mockUpdate).toHaveBeenLastCalledWith('c1', { data: { strength: 18 } })
  })

  it('keeps nothing when that save fails', async () => {
    mockUpdate.mockRejectedValue(new Error('offline'))
    await editThenSignOutElsewhere()
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(1))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(localStorage.getItem(KEY)).toBeNull()
  })
})
