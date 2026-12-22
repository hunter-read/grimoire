import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConnectorConnection, ConnectorInfo } from '../../api/connectors'
import SendDialog from './SendDialog'
import { setConnectors } from './useConnectors'

const api = vi.hoisted(() => ({
  list: vi.fn(),
  targets: vi.fn(),
  sent: vi.fn(),
  send: vi.fn(),
}))
vi.mock('../../api/connectors', () => ({ connectors: api }))

const SERVER: ConnectorConnection = {
  id: 'c-server',
  label: '',
  address: 'http://cozy:4000',
  open_address: 'http://cozy:4000',
  uses_instance: true,
  key_hint: 'abcd',
  account: null,
  checked_at: null,
  updated_at: null,
  problem: null,
  key_help_url: '',
}

const OWN: ConnectorConnection = {
  ...SERVER,
  id: 'c-own',
  label: 'Friday group',
  address: 'https://friday.example.org',
  open_address: 'https://friday.example.org',
  uses_instance: false,
}

function connector(overrides: Partial<ConnectorInfo> = {}): ConnectorInfo {
  return {
    id: 'cozy',
    name: 'CozyVTT',
    description: '',
    homepage: '',
    address_label: '',
    address_placeholder: '',
    fixed_address: false,
    instance_address: 'http://cozy:4000',
    user_addresses: true,
    key_label: 'API key',
    key_help: '',
    key_help_url: '',
    sends: {
      map: {
        label: '',
        targets: { gm_campaign: { label: 'Campaign', required: true } },
        options: {
          grid_size: {
            label: 'Grid size',
            type: 'number',
            default: 70,
            help: 'px',
            min: 10,
            max: 500,
            choices: [],
          },
          walls: {
            label: 'Object walls',
            type: 'boolean',
            default: true,
            help: '',
            min: null,
            max: null,
            choices: [],
          },
          layer: {
            label: 'Layer',
            type: 'select',
            default: 'a',
            help: '',
            min: null,
            max: null,
            choices: [
              { value: 'a', label: 'Above' },
              { value: 'b', label: 'Below' },
            ],
          },
          note: {
            label: 'Note',
            type: 'text',
            default: null,
            help: '',
            min: null,
            max: null,
            choices: [],
          },
        },
      },
      token: {
        label: '',
        targets: { campaign: { label: 'Campaign', required: false } },
        options: {},
      },
    },
    connections: [SERVER],
    ...overrides,
  } as ConnectorInfo
}

function open(props: Partial<Parameters<typeof SendDialog>[0]> = {}) {
  const onClose = vi.fn()
  render(
    <MemoryRouter>
      <SendDialog
        subject={{ kind: 'map', id: 'm1' }}
        title="Cave"
        connectorId="cozy"
        onClose={onClose}
        {...props}
      />
    </MemoryRouter>
  )
  return onClose
}

beforeEach(() => {
  setConnectors(null)
  vi.clearAllMocks()
  api.targets.mockResolvedValue({
    items: [
      { id: 'c1', name: 'Dragon Heist', detail: 'GM' },
      { id: 'c2', name: 'Curse', detail: null },
    ],
  })
  api.sent.mockResolvedValue({ sends: [] })
  api.list.mockResolvedValue({ connectors: [connector()] })
})

describe('SendDialog', () => {
  it('sends with the first campaign and the defaults', async () => {
    api.send.mockResolvedValue({
      updated: false,
      remote_id: null,
      link: 'http://cozy:4000/campaigns/c1',
    })
    open()
    const select = await screen.findByLabelText('Campaign')
    await waitFor(() => expect((select as HTMLSelectElement).value).toBe('c1'))
    expect(screen.getByRole('option', { name: 'Dragon Heist (GM)' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Send to CozyVTT' }))
    await screen.findByText('Sent to CozyVTT.')
    expect(api.send).toHaveBeenCalledWith({ kind: 'map', id: 'm1' }, 'cozy', {
      targets: { gm_campaign: 'c1' },
      options: { grid_size: 70, walls: true, layer: 'a' },
      connection_id: 'c-server',
    })
    expect(screen.getByRole('link', { name: 'Open in CozyVTT' })).toHaveAttribute(
      'href',
      'http://cozy:4000/campaigns/c1'
    )
  })

  it('sends the options as changed', async () => {
    api.send.mockResolvedValue({ updated: true, remote_id: 'x', link: null })
    open()
    await waitFor(() =>
      expect((screen.getByLabelText('Campaign') as HTMLSelectElement).value).toBe('c1')
    )
    await userEvent.selectOptions(screen.getByLabelText('Campaign'), 'c2')
    const grid = screen.getByLabelText('Grid size')
    await userEvent.clear(grid)
    await userEvent.type(grid, '100')
    await userEvent.click(screen.getByLabelText('Object walls'))
    await userEvent.selectOptions(screen.getByLabelText('Layer'), 'b')
    await userEvent.type(screen.getByLabelText('Note'), 'hi')
    await userEvent.click(screen.getByRole('button', { name: 'Send to CozyVTT' }))
    await screen.findByText('Updated on CozyVTT.')
    expect(api.send).toHaveBeenCalledWith(expect.anything(), 'cozy', {
      targets: { gm_campaign: 'c2' },
      options: { grid_size: 100, walls: false, layer: 'b', note: 'hi' },
      connection_id: 'c-server',
    })
  })

  it('shows what the service said when a send fails', async () => {
    api.send.mockRejectedValue(new Error('This API key needs write access to maps'))
    open()
    await waitFor(() =>
      expect((screen.getByLabelText('Campaign') as HTMLSelectElement).value).toBe('c1')
    )
    await userEvent.click(screen.getByRole('button', { name: 'Send to CozyVTT' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('needs write access to maps')
  })

  it('says when it went to the same place before', async () => {
    api.sent.mockResolvedValue({
      sends: [
        {
          connector_id: 'cozy',
          address: 'http://cozy:4000',
          targets: { gm_campaign: 'c1' },
          sent_at: '2026-12-01T00:00:00Z',
          updates: false,
        },
      ],
    })
    open()
    expect(await screen.findByTestId('send-before')).toHaveTextContent(
      'Sending again makes another copy'
    )
  })

  it('ignores a send to another address', async () => {
    api.sent.mockResolvedValue({
      sends: [
        {
          connector_id: 'cozy',
          address: 'https://elsewhere.example',
          targets: { gm_campaign: 'c1' },
          sent_at: '2026-12-01T00:00:00Z',
          updates: true,
        },
      ],
    })
    open()
    await waitFor(() =>
      expect((screen.getByLabelText('Campaign') as HTMLSelectElement).value).toBe('c1')
    )
    expect(screen.queryByTestId('send-before')).not.toBeInTheDocument()
  })

  it('sends the first choice of a select with no default', async () => {
    const c = connector()
    c.sends.map.options.layer = { ...c.sends.map.options.layer, default: null }
    api.list.mockResolvedValue({ connectors: [c] })
    api.send.mockResolvedValue({ updated: false, remote_id: null, link: null })
    open()
    await waitFor(() =>
      expect((screen.getByLabelText('Campaign') as HTMLSelectElement).value).toBe('c1')
    )
    await userEvent.click(screen.getByRole('button', { name: 'Send to CozyVTT' }))
    await waitFor(() =>
      expect(api.send).toHaveBeenCalledWith(expect.anything(), 'cozy', {
        targets: { gm_campaign: 'c1' },
        options: { grid_size: 70, walls: true, layer: 'a' },
        connection_id: 'c-server',
      })
    )
  })

  it('shows a caution it was given', async () => {
    open({ notice: 'Only some people can read this page.' })
    expect(await screen.findByTestId('send-notice')).toHaveTextContent('Only some people')
  })

  it('points to settings when not connected', async () => {
    api.list.mockResolvedValue({ connectors: [connector({ connections: [] })] })
    const onClose = open()
    const link = await screen.findByRole('link', { name: 'Open settings' })
    expect(link).toHaveAttribute('href', '/settings/connections#connectors')
    expect(screen.getByText(/Connect your CozyVTT account first/)).toBeInTheDocument()
    expect(api.targets).not.toHaveBeenCalled()
    await userEvent.click(link)
    expect(onClose).toHaveBeenCalled()
  })

  it('names the problem with a saved connection', async () => {
    const c = connector()
    c.connections = [{ ...SERVER, problem: 'address_changed' }]
    api.list.mockResolvedValue({ connectors: [c] })
    open()
    expect(await screen.findByText(/address for CozyVTT changed/)).toBeInTheDocument()
  })

  it('offers no campaign for an optional target', async () => {
    api.send.mockResolvedValue({ updated: false, remote_id: null, link: null })
    open({ subject: { kind: 'token', id: 't1' } })
    const select = await screen.findByLabelText('Campaign')
    await screen.findByRole('option', { name: 'Curse' })
    expect((select as HTMLSelectElement).value).toBe('')
    await userEvent.click(screen.getByRole('button', { name: 'Send to CozyVTT' }))
    await waitFor(() =>
      expect(api.send).toHaveBeenCalledWith(expect.anything(), 'cozy', {
        targets: {},
        options: {},
        connection_id: 'c-server',
      })
    )
  })

  it('says when targets cannot be listed', async () => {
    api.targets.mockRejectedValue(new Error('down'))
    open()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not ask CozyVTT')
    expect(screen.getByRole('button', { name: 'Send to CozyVTT' })).toBeDisabled()
  })

  it('says when there is nowhere to send', async () => {
    api.targets.mockResolvedValue({ items: [] })
    open()
    expect(await screen.findByText(/nowhere on CozyVTT/)).toBeInTheDocument()
  })

  it('lets you pick between services', async () => {
    const other = connector({ id: 'other', name: 'Other' })
    api.list.mockResolvedValue({ connectors: [connector(), other] })
    open({ connectorId: undefined })
    const picker = await screen.findByLabelText('Send to')
    expect(screen.getByRole('option', { name: 'Other' })).toBeInTheDocument()
    await userEvent.selectOptions(picker, 'other:c-server')
    await waitFor(() =>
      expect(api.targets).toHaveBeenCalledWith('other', 'gm_campaign', 'c-server')
    )
  })

  it("lets you pick between the server's own and one of yours", async () => {
    api.list.mockResolvedValue({ connectors: [connector({ connections: [SERVER, OWN] })] })
    api.sent.mockResolvedValue({
      sends: [
        {
          connector_id: 'cozy',
          address: OWN.address,
          targets: { gm_campaign: 'c1' },
          sent_at: '2026-12-01T00:00:00Z',
          updates: true,
        },
      ],
    })
    api.send.mockResolvedValue({ updated: true, remote_id: 'x', link: null })
    open()
    const picker = await screen.findByLabelText('Send to')
    // The menu named the service: its server's own comes first.
    expect((picker as HTMLSelectElement).value).toBe('cozy:c-server')
    expect(screen.getByRole('option', { name: "CozyVTT (this server's)" })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'CozyVTT (Friday group)' })).toBeInTheDocument()
    await waitFor(() => expect(api.targets).toHaveBeenCalledWith('cozy', 'gm_campaign', 'c-server'))
    // The earlier send went to the other server.
    expect(screen.queryByTestId('send-before')).not.toBeInTheDocument()
    await userEvent.selectOptions(picker, 'cozy:c-own')
    await waitFor(() => expect(api.targets).toHaveBeenCalledWith('cozy', 'gm_campaign', 'c-own'))
    await waitFor(() =>
      expect((screen.getByLabelText('Campaign') as HTMLSelectElement).value).toBe('c1')
    )
    expect(await screen.findByTestId('send-before')).toHaveTextContent('updates that copy')
    await userEvent.click(screen.getByRole('button', { name: 'Send to CozyVTT' }))
    await waitFor(() =>
      expect(api.send).toHaveBeenCalledWith(
        expect.anything(),
        'cozy',
        expect.objectContaining({ connection_id: 'c-own' })
      )
    )
  })

  it('says when nothing takes this kind', async () => {
    open({ subject: { kind: 'audio', id: 'a1' } })
    expect(await screen.findByText(/No service this can be sent to/)).toBeInTheDocument()
  })

  it('closes from the close button and the backdrop', async () => {
    const onClose = open()
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    await userEvent.click(screen.getByRole('dialog'))
    expect(onClose).toHaveBeenCalledTimes(2)
  })
})
