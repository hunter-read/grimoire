import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useState } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CharacterDetailView from './CharacterDetailView'
import { AuthProvider, useAuth, type AuthUser } from '../context/AuthContext'
import { setAccessToken } from '../api/accessToken'
import { characterDraftKey } from '../utils/noteDrafts'

// Signing out closes the sheet with nobody left to save its edits as or keep
// them for: nothing is sent and nothing is left in the browser. A session that
// only ran out still keeps them. These sign in and out through AuthProvider,
// so they follow what logout() really does, in its order.

const mockGet = vi.fn()
const mockGetSchema = vi.fn()
const mockUpdate = vi.fn()

// An access token as the server mints them: `sub` is the user's id.
const tokenFor = (userId: string) => `h.${btoa(JSON.stringify({ sub: userId }))}.s`

vi.mock('../api', async () => {
  const token = await vi.importActual<typeof import('../api/accessToken')>('../api/accessToken')
  return {
    ...token,
    // Resumes the session from the refresh cookie, as on a fresh page load.
    refreshAccessToken: () => {
      const fresh = `h.${btoa(JSON.stringify({ sub: '7' }))}.s`
      token.setAccessToken(fresh)
      return Promise.resolve(fresh)
    },
    auth: { logout: () => Promise.resolve() },
    campaigns: { list: () => Promise.resolve([]) },
    characters: {
      get: (...a: unknown[]) => mockGet(...a),
      getSchema: (...a: unknown[]) => mockGetSchema(...a),
      update: (...a: unknown[]) => mockUpdate(...a),
      portraitUrl: () => '',
      imageUrl: () => '',
    },
  }
})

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

const ME = { id: '7', username: 'ash', role: 'player' }
const KEY = characterDraftKey('7', 'c1')

// The app's shell, cut down: the sheet shows while signed in, until left.
function Shell() {
  const auth = useAuth()!
  const [open, setOpen] = useState(true)
  return (
    <>
      <button onClick={auth.logout}>sign out</button>
      <button onClick={() => setOpen(false)}>leave</button>
      <button
        onClick={() =>
          auth.login(tokenFor('8'), {
            id: '8',
            username: 'bo',
            role: 'player',
          } as unknown as AuthUser)
        }
      >
        sign in as someone else
      </button>
      {auth.status === 'authenticated' && open ? <CharacterDetailView /> : null}
    </>
  )
}

const renderApp = () =>
  render(
    <MemoryRouter>
      <AuthProvider>
        <Shell />
      </AuthProvider>
    </MemoryRouter>
  )

const click = (name: string) => userEvent.click(screen.getByRole('button', { name }))

async function setField(label: string, value: string) {
  const input = await screen.findByLabelText(label)
  await userEvent.clear(input)
  await userEvent.type(input, value)
}

const saveSent = (times: number) =>
  waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(times), { timeout: 3000 })

// Long enough for anything still queued to have run.
const settle = () => new Promise((resolve) => setTimeout(resolve, 50))

function keptDrafts() {
  const keys: string[] = []
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i)
    if (k?.startsWith('grimoire:character-draft:')) keys.push(k)
  }
  return keys
}

// A save the test settles by hand, to act while it is still out.
function heldSave() {
  let settleIt: { resolve: () => void; reject: (e: Error) => void } | null = null
  mockUpdate.mockImplementationOnce(
    (_id: string, body: { data?: Record<string, unknown> }) =>
      new Promise((resolve, reject) => {
        settleIt = {
          resolve: () => resolve({ ...CHARACTER, data: { ...CHARACTER.data, ...body.data } }),
          reject,
        }
      })
  )
  return {
    succeed: () => settleIt!.resolve(),
    fail: (error: Error) => settleIt!.reject(error),
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  setAccessToken(null)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      const body = url === '/api/auth/status' ? { initialized: true } : ME
      return { ok: true, json: async () => body }
    })
  )
  mockGet.mockResolvedValue(CHARACTER)
  mockGetSchema.mockResolvedValue({ document: DOCUMENT })
  mockUpdate.mockImplementation((_id, body) =>
    Promise.resolve({ ...CHARACTER, data: { ...CHARACTER.data, ...(body.data || {}) } })
  )
})

afterEach(() => {
  setAccessToken(null)
  vi.unstubAllGlobals()
})

describe('signing out with an edit still to save', () => {
  it('neither sends it nor keeps it in the browser', async () => {
    renderApp()
    await setField('Strength', '18')
    await click('sign out')
    await settle()
    expect(screen.queryByLabelText('Strength')).not.toBeInTheDocument()
    expect(mockUpdate).not.toHaveBeenCalled()
    expect(keptDrafts()).toEqual([])
    // Nothing went out without a token to undo what signing out set.
    expect(sessionStorage.getItem('grimoire:suppress_oidc_autolaunch')).toBe('1')
  })

  it('keeps nothing when the closing save fails after signing out', async () => {
    const closing = heldSave()
    renderApp()
    await setField('Strength', '18')
    await click('leave')
    await saveSent(1)
    await click('sign out')
    closing.fail(Object.assign(new Error('Unauthorized'), { status: 401 }))
    await settle()
    expect(keptDrafts()).toEqual([])
  })

  it('keeps nothing when a save still out fails after signing out', async () => {
    const first = heldSave()
    renderApp()
    await setField('Strength', '18')
    await saveSent(1)
    await click('sign out')
    first.fail(Object.assign(new Error('Unauthorized'), { status: 401 }))
    await settle()
    expect(keptDrafts()).toEqual([])
  })

  it('does not send a closing save still waiting behind another', async () => {
    const first = heldSave()
    renderApp()
    await setField('Strength', '18')
    await saveSent(1)
    await setField('Notes', 'bold')
    await click('leave')
    await click('sign out')
    first.succeed()
    await settle()
    expect(mockUpdate).toHaveBeenCalledTimes(1)
    expect(keptDrafts()).toEqual([])
  })

  it('does not send a rename still waiting behind a save', async () => {
    const first = heldSave()
    renderApp()
    await setField('Strength', '18')
    await saveSent(1)
    await setField('Name', 'Vexa')
    await userEvent.tab()
    await click('sign out')
    first.succeed()
    await settle()
    expect(mockUpdate).toHaveBeenCalledTimes(1)
    expect(sessionStorage.getItem('grimoire:suppress_oidc_autolaunch')).toBe('1')
  })
})

describe('a session that runs out with an edit still to save', () => {
  it('keeps an edit the server turned away for it', async () => {
    // The client's answer to a 401 it could not renew the token for.
    mockUpdate.mockImplementationOnce(() => {
      setAccessToken(null)
      return Promise.reject(Object.assign(new Error('Unauthorized'), { status: 401 }))
    })
    renderApp()
    await setField('Strength', '18')
    await saveSent(1)
    await click('leave')
    await waitFor(() => expect(localStorage.getItem(KEY)).not.toBeNull())
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({ data: { strength: 18 } })
    // Not sent again without a token.
    expect(mockUpdate).toHaveBeenCalledTimes(1)
  })

  it("does not send it with someone else's token, but keeps it", async () => {
    const first = heldSave()
    renderApp()
    await setField('Strength', '18')
    await saveSent(1)
    await setField('Notes', 'bold')
    await click('leave')
    setAccessToken(null)
    await click('sign in as someone else')
    first.succeed()
    await waitFor(() => expect(localStorage.getItem(KEY)).not.toBeNull())
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({ data: { notes: 'bold' } })
    expect(mockUpdate).toHaveBeenCalledTimes(1)
  })
})
