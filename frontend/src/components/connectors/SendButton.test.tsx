import { render, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuth } from '../../context/AuthContext'
import SendButton from './SendButton'
import useSendMenuItems from './useSendMenuItems'
import { refreshConnectors, setConnectors } from './useConnectors'

const api = vi.hoisted(() => ({
  list: vi.fn(),
  targets: vi.fn(() => Promise.resolve({ items: [] })),
  sent: vi.fn(() => Promise.resolve({ sends: [] })),
}))
vi.mock('../../api/connectors', () => ({ connectors: api }))
vi.mock('../../context/AuthContext', () => ({ useAuth: vi.fn() }))

const mockAuth = vi.mocked(useAuth)

const COZY = {
  id: 'cozy',
  name: 'CozyVTT',
  sends: { character: { label: '', targets: {}, options: {} } },
  connection: null,
}

function signIn(role: string) {
  mockAuth.mockReturnValue({ user: { id: 'u', role } } as never)
}

beforeEach(() => {
  vi.clearAllMocks()
  setConnectors(null)
  api.list.mockResolvedValue({ connectors: [COZY] })
  signIn('player')
})

describe('SendButton', () => {
  it('opens the dialog for the one service that takes it', async () => {
    render(
      <MemoryRouter>
        <SendButton subject={{ kind: 'character', id: 'c1' }} title="Mira" />
      </MemoryRouter>
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Send to CozyVTT' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('Mira')
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('names no service when several take it', async () => {
    api.list.mockResolvedValue({ connectors: [COZY, { ...COZY, id: 'b', name: 'B' }] })
    render(
      <MemoryRouter>
        <SendButton subject={{ kind: 'character', id: 'c1' }} title="Mira" />
      </MemoryRouter>
    )
    expect(
      await screen.findByRole('button', { name: 'Send to another service' })
    ).toBeInTheDocument()
  })

  it('shows nothing when no service takes it', async () => {
    const { container } = render(<SendButton subject={{ kind: 'map', id: 'm1' }} title="Cave" />)
    await waitFor(() => expect(api.list).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('shows nothing to a guest, and does not ask', () => {
    signIn('guest')
    const { container } = render(
      <SendButton subject={{ kind: 'character', id: 'c1' }} title="Mira" />
    )
    expect(container).toBeEmptyDOMElement()
    expect(api.list).not.toHaveBeenCalled()
  })
})

describe('useConnectors', () => {
  it("asks again for someone else, never showing the last person's", async () => {
    const first = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    await waitFor(() => expect(first.result.current).toHaveLength(1))
    first.unmount()
    mockAuth.mockReturnValue({ user: { id: 'someone-else', role: 'player' } } as never)
    api.list.mockResolvedValue({ connectors: [] })
    const second = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    // Nothing cached is handed over while the new list loads.
    expect(second.result.current).toEqual([])
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2))
    expect(second.result.current).toEqual([])
  })
})

describe('refreshConnectors', () => {
  it('shows a connector installed after the page loaded, without a reload', async () => {
    api.list.mockResolvedValue({ connectors: [] })
    const { result } = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(1))
    expect(result.current).toEqual([])
    api.list.mockResolvedValue({ connectors: [COZY] })
    refreshConnectors()
    await waitFor(() => expect(result.current).toHaveLength(1))
  })

  it('keeps the list on screen when the new one cannot be had', async () => {
    const { result } = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    await waitFor(() => expect(result.current).toHaveLength(1))
    api.list.mockRejectedValue(new Error('offline'))
    refreshConnectors()
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(result.current).toHaveLength(1)
  })
})

describe('useConnectors, signing in while a list loads', () => {
  it("never hands the last person's list to the next", async () => {
    let answer: (value: unknown) => void = () => {}
    api.list.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
    const first = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    first.unmount()
    mockAuth.mockReturnValue({ user: { id: 'next-person', role: 'player' } } as never)
    api.list.mockResolvedValue({ connectors: [] })
    const second = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2))
    answer({ connectors: [COZY] })
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(second.result.current).toEqual([])
  })
})

describe('useSendMenuItems', () => {
  it('gives one entry per service that takes the kind', async () => {
    const { result } = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    await waitFor(() => expect(result.current).toHaveLength(1))
    expect(result.current[0].key).toBe('send-cozy')
    expect(result.current[0].label).toBe('Send to CozyVTT')
    const onClose = vi.fn()
    render(<MemoryRouter>{result.current[0].render(onClose)}</MemoryRouter>)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('gives nothing without a subject or to a guest', async () => {
    const none = renderHook(() => useSendMenuItems(null, ''))
    expect(none.result.current).toEqual([])
    signIn('guest')
    const guest = renderHook(() => useSendMenuItems({ kind: 'character', id: 'c1' }, 'Mira'))
    expect(guest.result.current).toEqual([])
  })
})
