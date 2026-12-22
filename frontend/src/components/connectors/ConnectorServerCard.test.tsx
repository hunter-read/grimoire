import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConnectorInfo } from '../../api/connectors'
import ConnectorServerCard from './ConnectorServerCard'
import ConnectorServersSection from './ConnectorServersSection'
import { setConnectors } from './useConnectors'

const api = vi.hoisted(() => ({ list: vi.fn(), updateSettings: vi.fn() }))
vi.mock('../../api/connectors', () => ({ connectors: api }))
vi.mock('../../context/AuthContext', () => ({ useAuth: () => ({ user: { id: 'admin' } }) }))

function connector(overrides: Partial<ConnectorInfo> = {}): ConnectorInfo {
  return {
    id: 'cozy',
    name: 'CozyVTT',
    fixed_address: false,
    instance_address: 'http://cozy:4000',
    instance_public_address: null,
    user_addresses: true,
    instance_address_pinned: false,
    instance_public_address_pinned: false,
    sends: {},
    connections: [],
    ...overrides,
  } as ConnectorInfo
}

function renderCard(c: ConnectorInfo) {
  const onChanged = vi.fn(() => Promise.resolve())
  const view = render(<ConnectorServerCard connector={c} onChanged={onChanged} />)
  return { onChanged, ...view }
}

beforeEach(() => {
  vi.clearAllMocks()
  setConnectors(null)
  api.updateSettings.mockResolvedValue({})
})

describe('ConnectorServerCard', () => {
  it("saves the server's address, the one people open, and whether others are allowed", async () => {
    const { onChanged } = renderCard(connector())
    const address = screen.getByLabelText("This server's CozyVTT address")
    await userEvent.clear(address)
    await userEvent.type(address, 'http://cozyvtt-backend:4000')
    await userEvent.type(
      screen.getByLabelText('Where people open CozyVTT in a browser'),
      'https://vtt.example.com'
    )
    await userEvent.click(screen.getByLabelText('Let people use a different CozyVTT server'))
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith('cozy', {
        instance_address: 'http://cozyvtt-backend:4000',
        instance_public_address: 'https://vtt.example.com',
        allow_user_addresses: false,
      })
    )
    expect(onChanged).toHaveBeenCalled()
    expect(await screen.findByText('Saved.')).toBeInTheDocument()
  })

  it('leaves pinned addresses alone', async () => {
    renderCard(
      connector({
        instance_address_pinned: true,
        instance_public_address: 'https://vtt.example.com',
        instance_public_address_pinned: true,
      })
    )
    expect(screen.getByLabelText("This server's CozyVTT address")).toBeDisabled()
    const open = screen.getByLabelText('Where people open CozyVTT in a browser')
    expect(open).toBeDisabled()
    expect(open).toHaveValue('https://vtt.example.com')
    expect(screen.getAllByText(/CONNECTOR_ADDRESSES/)).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith('cozy', {
        instance_address: undefined,
        instance_public_address: undefined,
        allow_user_addresses: true,
      })
    )
  })

  it('shows what went wrong', async () => {
    api.updateSettings.mockRejectedValue(new Error('That address is not a valid URL'))
    renderCard(connector())
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That address is not a valid URL')
  })

  it('follows settings that change under it', () => {
    const onChanged = vi.fn(() => Promise.resolve())
    const { rerender } = render(
      <ConnectorServerCard connector={connector()} onChanged={onChanged} />
    )
    rerender(
      <ConnectorServerCard
        connector={connector({ instance_address: 'http://moved:1', user_addresses: false })}
        onChanged={onChanged}
      />
    )
    expect(screen.getByLabelText("This server's CozyVTT address")).toHaveValue('http://moved:1')
    expect(screen.getByLabelText('Let people use a different CozyVTT server')).not.toBeChecked()
  })
})

describe('ConnectorServersSection', () => {
  it('lists each service with an address to set', async () => {
    api.list.mockResolvedValue({
      connectors: [connector(), connector({ id: 'chat', name: 'Chat', fixed_address: true })],
    })
    render(<ConnectorServersSection />)
    expect(await screen.findByRole('heading', { name: 'CozyVTT' })).toBeInTheDocument()
    // One with an address of its own has nothing to set.
    expect(screen.queryByRole('heading', { name: 'Chat' })).toBeNull()
  })

  it('reloads after saving', async () => {
    api.list.mockResolvedValue({ connectors: [connector()] })
    render(<ConnectorServersSection />)
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2))
  })
})
