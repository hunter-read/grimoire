import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConnectorInfo } from '../../api/connectors'
import ConnectorCard from './ConnectorCard'
import ConnectorsSection from './ConnectorsSection'
import { setConnectors } from './useConnectors'

const api = vi.hoisted(() => ({
  list: vi.fn(),
  saveConnection: vi.fn(),
  removeConnection: vi.fn(),
  testConnection: vi.fn(),
  updateSettings: vi.fn(),
}))
vi.mock('../../api/connectors', () => ({ connectors: api }))

function connector(overrides: Partial<ConnectorInfo> = {}): ConnectorInfo {
  return {
    id: 'cozy',
    name: 'CozyVTT',
    description: 'Send to CozyVTT.',
    homepage: '',
    address_label: 'CozyVTT address',
    address_placeholder: 'https://vtt.example.com',
    fixed_address: false,
    instance_address: 'http://cozy:4000',
    user_addresses: true,
    key_label: 'API key',
    key_help: 'Make one on your Profile page.',
    key_help_url: 'http://cozy:4000/profile',
    sends: {},
    connection: null,
    instance_address_pinned: false,
    instance_public_address: null,
    instance_public_address_pinned: false,
    ...overrides,
  } as ConnectorInfo
}

const CONNECTED = {
  address: 'http://cozy:4000',
  uses_instance: true,
  key_hint: 'abcd',
  account: 'mira',
  checked_at: null,
  updated_at: null,
  problem: null,
}

function renderCard(c: ConnectorInfo, isAdmin = false) {
  const onChanged = vi.fn(() => Promise.resolve())
  render(<ConnectorCard connector={c} isAdmin={isAdmin} onChanged={onChanged} />)
  return onChanged
}

beforeEach(() => {
  vi.clearAllMocks()
  setConnectors(null)
  api.saveConnection.mockResolvedValue({})
  api.removeConnection.mockResolvedValue(undefined)
  api.testConnection.mockResolvedValue({})
  api.updateSettings.mockResolvedValue({})
})

describe('ConnectorCard', () => {
  it("saves a key for the server's own address", async () => {
    const onChanged = renderCard(connector())
    const save = screen.getByRole('button', { name: 'Check and save' })
    expect(save).toBeDisabled()
    await userEvent.type(screen.getByLabelText('API key'), 'cozy_secret')
    await userEvent.click(save)
    await waitFor(() =>
      expect(api.saveConnection).toHaveBeenCalledWith('cozy', { key: 'cozy_secret', address: null })
    )
    expect(onChanged).toHaveBeenCalled()
    expect(await screen.findByText('Connected to CozyVTT.')).toBeInTheDocument()
    // The field empties: a key is never shown again.
    expect(screen.getByLabelText('API key')).toHaveValue('')
  })

  it('saves a key for your own address', async () => {
    renderCard(connector())
    await userEvent.click(screen.getByLabelText('My own CozyVTT'))
    await userEvent.type(screen.getByLabelText('CozyVTT address'), 'https://vtt.example.com')
    await userEvent.type(screen.getByLabelText('API key'), 'cozy_secret')
    await userEvent.click(screen.getByRole('button', { name: 'Check and save' }))
    await waitFor(() =>
      expect(api.saveConnection).toHaveBeenCalledWith('cozy', {
        key: 'cozy_secret',
        address: 'https://vtt.example.com',
      })
    )
  })

  it('shows what went wrong', async () => {
    api.saveConnection.mockRejectedValue(new Error('CozyVTT refused the key.'))
    renderCard(connector())
    await userEvent.type(screen.getByLabelText('API key'), 'cozy_bad')
    await userEvent.click(screen.getByRole('button', { name: 'Check and save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('CozyVTT refused the key.')
  })

  it('shows a saved connection, and tests and removes it', async () => {
    renderCard(connector({ connection: CONNECTED }))
    expect(screen.getByText('Connected to http://cozy:4000')).toBeInTheDocument()
    expect(screen.getByText(/Key ending …abcd/)).toHaveTextContent('Account: mira')
    expect(screen.getByLabelText('New API key (replaces the saved one)')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Test' }))
    expect(await screen.findByText('CozyVTT accepted the key.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Remove key' }))
    await waitFor(() => expect(api.removeConnection).toHaveBeenCalledWith('cozy'))
  })

  it('says what is wrong with a saved connection', () => {
    renderCard(connector({ connection: { ...CONNECTED, problem: 'key_unreadable', key_hint: '' } }))
    expect(screen.getByText(/can no longer be read/)).toBeInTheDocument()
    expect(screen.getByText(/Key saved/)).toBeInTheDocument()
  })

  it('opens on your own address when that is what was saved', () => {
    renderCard(
      connector({
        connection: { ...CONNECTED, uses_instance: false, address: 'https://own.example' },
      })
    )
    expect(screen.getByLabelText('CozyVTT address')).toHaveValue('https://own.example')
  })

  it("moves a saved own address to the server's once own ones are off", async () => {
    renderCard(
      connector({
        user_addresses: false,
        connection: {
          ...CONNECTED,
          uses_instance: false,
          address: 'https://own.example',
          problem: 'own_address_off',
        },
      })
    )
    expect(screen.queryByLabelText('CozyVTT address')).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('New API key (replaces the saved one)'), 'cozy_new')
    await userEvent.click(screen.getByRole('button', { name: 'Check and save' }))
    await waitFor(() =>
      expect(api.saveConnection).toHaveBeenCalledWith('cozy', { key: 'cozy_new', address: null })
    )
  })

  it('follows server settings that change', () => {
    const onChanged = vi.fn(() => Promise.resolve())
    const { rerender } = render(
      <ConnectorCard connector={connector()} isAdmin onChanged={onChanged} />
    )
    rerender(
      <ConnectorCard
        connector={connector({ instance_address: 'http://moved:1' })}
        isAdmin
        onChanged={onChanged}
      />
    )
    expect(screen.getByLabelText("This server's CozyVTT address")).toHaveValue('http://moved:1')
  })

  it('needs an address when the server has none and own ones are off', () => {
    renderCard(connector({ instance_address: null, user_addresses: false }))
    expect(screen.getByText(/has to set this server's CozyVTT address/)).toBeInTheDocument()
  })

  it('has no address to choose for a fixed service', () => {
    renderCard(
      connector({
        fixed_address: true,
        instance_address: 'https://api.example',
        user_addresses: false,
      })
    )
    expect(screen.queryByLabelText('CozyVTT address')).not.toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
  })

  it("lets an admin set the server's address", async () => {
    renderCard(connector(), true)
    const address = screen.getByLabelText("This server's CozyVTT address")
    await userEvent.clear(address)
    await userEvent.type(address, 'http://cozyvtt-backend:4000')
    await userEvent.click(screen.getByLabelText(/Let people connect to their own CozyVTT/))
    await userEvent.click(screen.getByRole('button', { name: 'Save server settings' }))
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith('cozy', {
        instance_address: 'http://cozyvtt-backend:4000',
        instance_public_address: '',
        allow_user_addresses: false,
      })
    )
    expect(await screen.findByText('Server settings saved.')).toBeInTheDocument()
  })

  it('leaves a pinned address alone', async () => {
    renderCard(connector({ instance_address_pinned: true }), true)
    expect(screen.getByLabelText("This server's CozyVTT address")).toBeDisabled()
    expect(screen.getByText(/CONNECTOR_ADDRESSES/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save server settings' }))
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith('cozy', {
        instance_address: undefined,
        instance_public_address: '',
        allow_user_addresses: true,
      })
    )
  })

  it('lets an admin give the address people open, for links', async () => {
    renderCard(connector(), true)
    await userEvent.type(
      screen.getByLabelText('Where people open CozyVTT in a browser'),
      'https://vtt.example.com'
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save server settings' }))
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith('cozy', {
        instance_address: 'http://cozy:4000',
        instance_public_address: 'https://vtt.example.com',
        allow_user_addresses: true,
      })
    )
  })

  it('leaves a pinned public address alone', async () => {
    renderCard(
      connector({
        instance_public_address: 'https://vtt.example.com',
        instance_public_address_pinned: true,
      }),
      true
    )
    const field = screen.getByLabelText('Where people open CozyVTT in a browser')
    expect(field).toBeDisabled()
    expect(field).toHaveValue('https://vtt.example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Save server settings' }))
    await waitFor(() =>
      expect(api.updateSettings).toHaveBeenCalledWith(
        'cozy',
        expect.objectContaining({ instance_public_address: undefined })
      )
    )
  })

  it("names the server's public address, not its internal one", () => {
    renderCard(connector({ instance_public_address: 'https://vtt.example.com' }))
    expect(screen.getByText(/https:\/\/vtt\.example\.com/)).toBeInTheDocument()
    expect(screen.queryByText(/http:\/\/cozy:4000/)).not.toBeInTheDocument()
  })
})

describe('ConnectorsSection', () => {
  it('lists every connector', async () => {
    api.list.mockResolvedValue({ connectors: [connector(), connector({ id: 'b', name: 'Other' })] })
    render(<ConnectorsSection isAdmin={false} />)
    expect(await screen.findByRole('heading', { name: 'CozyVTT' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Other' })).toBeInTheDocument()
  })

  it('reloads after a change', async () => {
    api.list.mockResolvedValue({ connectors: [connector()] })
    render(<ConnectorsSection isAdmin={false} />)
    await userEvent.type(await screen.findByLabelText('API key'), 'cozy_secret')
    await userEvent.click(screen.getByRole('button', { name: 'Check and save' }))
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2))
  })

  it('treats a failed list as none', async () => {
    api.list.mockRejectedValue(new Error('down'))
    render(<ConnectorsSection isAdmin={false} />)
    await waitFor(() => expect(screen.queryByRole('heading', { level: 4 })).not.toBeInTheDocument())
  })
})
