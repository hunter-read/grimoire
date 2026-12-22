import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConnectorConnection, ConnectorInfo } from '../../api/connectors'
import ConnectorCard from './ConnectorCard'
import ConnectorsSection from './ConnectorsSection'
import { setConnectors } from './useConnectors'

const api = vi.hoisted(() => ({
  list: vi.fn(),
  saveConnection: vi.fn(),
  updateConnection: vi.fn(),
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
    instance_public_address: 'https://vtt.example.com',
    user_addresses: true,
    key_label: 'API key',
    key_help: 'Make one on your Profile page.',
    key_help_url: 'https://vtt.example.com/profile',
    key_help_path: '/profile',
    sends: {},
    connections: [],
    ...overrides,
  } as ConnectorInfo
}

function connection(overrides: Partial<ConnectorConnection> = {}): ConnectorConnection {
  return {
    id: 'c-server',
    label: '',
    address: 'http://cozy:4000',
    open_address: 'https://vtt.example.com',
    uses_instance: true,
    key_hint: 'abcd',
    account: 'mira',
    checked_at: null,
    updated_at: null,
    problem: null,
    key_help_url: 'https://vtt.example.com/profile',
    ...overrides,
  }
}

const OWN = connection({
  id: 'c-own',
  label: 'Friday group',
  address: 'https://friday.example.org',
  open_address: 'https://friday.example.org',
  uses_instance: false,
  key_hint: 'wxyz',
  account: null,
  key_help_url: 'https://friday.example.org/profile',
})

function inRouter(ui: ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>)
}

function renderCard(c: ConnectorInfo, isAdmin = false) {
  const onChanged = vi.fn(() => Promise.resolve())
  inRouter(<ConnectorCard connector={c} isAdmin={isAdmin} onChanged={onChanged} />)
  return onChanged
}

const serverPart = () =>
  screen.getByRole('heading', { name: "This server's CozyVTT" }).closest('div')!.parentElement!
const ownPart = () =>
  screen.getByRole('heading', { name: 'Your own CozyVTT servers' }).parentElement!

beforeEach(() => {
  vi.clearAllMocks()
  setConnectors(null)
  api.saveConnection.mockResolvedValue({})
  api.updateConnection.mockResolvedValue({})
  api.removeConnection.mockResolvedValue(undefined)
  api.testConnection.mockResolvedValue({})
  api.updateSettings.mockResolvedValue({})
})

describe('ConnectorCard', () => {
  it("saves a key for this server's own", async () => {
    const onChanged = renderCard(connector())
    // Named by where people open it, not the Docker address.
    expect(within(serverPart()).getByText('vtt.example.com')).toBeInTheDocument()
    const save = within(serverPart()).getByRole('button', { name: 'Check and save' })
    expect(save).toBeDisabled()
    await userEvent.type(within(serverPart()).getByLabelText('API key'), 'cozy_secret')
    await userEvent.click(save)
    await waitFor(() =>
      expect(api.saveConnection).toHaveBeenCalledWith('cozy', { key: 'cozy_secret', address: null })
    )
    expect(onChanged).toHaveBeenCalled()
    // The field empties: a key is never shown again.
    expect(within(serverPart()).getByLabelText('API key')).toHaveValue('')
    expect(
      within(serverPart()).getByRole('link', { name: 'Make a key in CozyVTT' })
    ).toHaveAttribute('href', 'https://vtt.example.com/profile')
  })

  it('shows what went wrong', async () => {
    api.saveConnection.mockRejectedValue(new Error('CozyVTT refused the key.'))
    renderCard(connector())
    await userEvent.type(within(serverPart()).getByLabelText('API key'), 'cozy_bad')
    await userEvent.click(within(serverPart()).getByRole('button', { name: 'Check and save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('CozyVTT refused the key.')
  })

  it('adds a server of your own, with a name', async () => {
    const onChanged = renderCard(connector({ connections: [connection()] }))
    await userEvent.click(screen.getByRole('button', { name: 'Add a CozyVTT server' }))
    const form = ownPart()
    await userEvent.type(within(form).getByLabelText('Name'), 'Friday group')
    await userEvent.type(
      within(form).getByLabelText('CozyVTT address'),
      'https://friday.example.org/'
    )
    // No link is built from a typed address; the add-on's hint says where to look.
    expect(within(form).queryByRole('link', { name: 'Make a key in CozyVTT' })).toBeNull()
    expect(within(form).getByText('Make one on your Profile page.')).toBeInTheDocument()
    await userEvent.type(within(form).getByLabelText('API key'), 'cozy_other')
    await userEvent.click(within(form).getByRole('button', { name: 'Check and save' }))
    await waitFor(() =>
      expect(api.saveConnection).toHaveBeenCalledWith('cozy', {
        key: 'cozy_other',
        address: 'https://friday.example.org/',
        label: 'Friday group',
      })
    )
    expect(onChanged).toHaveBeenCalled()
    expect(screen.queryByLabelText('Name')).not.toBeInTheDocument()
  })

  it('needs an address before saving your own', async () => {
    renderCard(connector())
    await userEvent.click(screen.getByRole('button', { name: 'Add a CozyVTT server' }))
    const form = ownPart()
    await userEvent.type(within(form).getByLabelText('API key'), 'cozy_other')
    expect(within(form).getByRole('button', { name: 'Check and save' })).toBeDisabled()
    expect(within(form).queryByRole('link', { name: 'Make a key in CozyVTT' })).toBeNull()
    await userEvent.click(within(form).getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Add a CozyVTT server' })).toBeInTheDocument()
  })

  it('offers a full key page when the add-on gives one', async () => {
    renderCard(connector({ key_help_path: '', key_help_url: 'https://help.example/keys' }))
    await userEvent.click(screen.getByRole('button', { name: 'Add a CozyVTT server' }))
    expect(within(ownPart()).getByRole('link', { name: 'Make a key in CozyVTT' })).toHaveAttribute(
      'href',
      'https://help.example/keys'
    )
  })

  it('lists the server and your own, each on its own', () => {
    renderCard(connector({ connections: [connection(), OWN] }))
    expect(within(serverPart()).getByText('Connected as mira')).toBeInTheDocument()
    expect(within(serverPart()).getByText(/Key ending …abcd/)).toBeInTheDocument()
    expect(within(serverPart()).queryByRole('button', { name: 'Rename' })).toBeNull()
    const own = ownPart()
    expect(within(own).getByText('Friday group')).toBeInTheDocument()
    expect(within(own).getByText('friday.example.org')).toBeInTheDocument()
    expect(within(own).getByText('Connected')).toBeInTheDocument()
    expect(within(own).getByRole('button', { name: 'Rename' })).toBeInTheDocument()
  })

  it('names an unnamed server of your own by its host', () => {
    renderCard(connector({ connections: [{ ...OWN, label: '' }] }))
    expect(within(ownPart()).getByText('friday.example.org')).toBeInTheDocument()
  })

  it('needs an address when the server has none and own ones are off', () => {
    renderCard(connector({ instance_address: null, user_addresses: false }))
    expect(screen.getByText(/has to set this server's CozyVTT address/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add a CozyVTT server' })).toBeNull()
  })

  it('offers only your own when the server has none', () => {
    renderCard(connector({ instance_address: null, instance_public_address: null }))
    expect(screen.queryByRole('heading', { name: "This server's CozyVTT" })).toBeNull()
    expect(screen.getByRole('button', { name: 'Add a CozyVTT server' })).toBeInTheDocument()
  })

  it("points an admin to where the server's address is set", () => {
    renderCard(connector({ instance_address: null }), true)
    expect(
      screen.getByRole('link', {
        name: "Set this server's CozyVTT address under Settings → Add-ons.",
      })
    ).toHaveAttribute('href', '/settings/addons#connector-servers')
  })

  it('keeps a server of your own listed once they are off, so it can be removed', () => {
    renderCard(
      connector({ user_addresses: false, connections: [{ ...OWN, problem: 'own_address_off' }] })
    )
    expect(
      within(ownPart()).getByText(/no longer connects to your own CozyVTT/)
    ).toBeInTheDocument()
    expect(within(ownPart()).getByRole('button', { name: 'Remove' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add a CozyVTT server' })).toBeNull()
  })

  it('takes one key for a service with an address of its own', async () => {
    renderCard(
      connector({
        fixed_address: true,
        instance_address: 'https://api.example',
        instance_public_address: null,
        user_addresses: false,
        key_help_url: 'https://api.example/keys',
      })
    )
    expect(screen.getByRole('heading', { name: 'Your CozyVTT key' })).toBeInTheDocument()
    expect(screen.queryByLabelText('CozyVTT address')).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Your own CozyVTT servers' })).toBeNull()
    await userEvent.type(screen.getByLabelText('API key'), 'k-123')
    await userEvent.click(screen.getByRole('button', { name: 'Check and save' }))
    await waitFor(() =>
      expect(api.saveConnection).toHaveBeenCalledWith('cozy', { key: 'k-123', address: null })
    )
  })

  it("shows a fixed service's saved key", () => {
    renderCard(
      connector({
        fixed_address: true,
        user_addresses: false,
        connections: [connection({ uses_instance: false, address: 'https://api.example' })],
      })
    )
    expect(screen.getByText('Connected as mira')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rename' })).toBeNull()
  })
})

describe('ConnectorsSection', () => {
  it('lists every connector', async () => {
    api.list.mockResolvedValue({ connectors: [connector(), connector({ id: 'b', name: 'Other' })] })
    inRouter(<ConnectorsSection isAdmin={false} />)
    expect(await screen.findByRole('heading', { name: 'CozyVTT' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Other' })).toBeInTheDocument()
  })

  it('reloads after a change', async () => {
    api.list.mockResolvedValue({ connectors: [connector()] })
    inRouter(<ConnectorsSection isAdmin={false} />)
    await screen.findByRole('heading', { name: 'CozyVTT' })
    await userEvent.type(within(serverPart()).getByLabelText('API key'), 'cozy_secret')
    await userEvent.click(within(serverPart()).getByRole('button', { name: 'Check and save' }))
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2))
  })

  it('treats a failed list as none', async () => {
    api.list.mockRejectedValue(new Error('down'))
    inRouter(<ConnectorsSection isAdmin={false} />)
    await waitFor(() => expect(screen.queryByRole('heading', { level: 4 })).not.toBeInTheDocument())
  })
})
