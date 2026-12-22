import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CampaignSendDialog from './CampaignSendDialog'
import { setConnectors } from './useConnectors'

const api = vi.hoisted(() => ({
  list: vi.fn(),
  targets: vi.fn(),
  send: vi.fn(),
}))
const campaignsApi = vi.hoisted(() => ({
  listResources: vi.fn(),
  listWikiPages: vi.fn(),
}))
vi.mock('../../api/connectors', () => ({ connectors: api }))
vi.mock('../../api/campaigns', () => ({ campaigns: campaignsApi }))

const CONNECTED = {
  id: 'c-server',
  label: '',
  address: 'http://cozy',
  open_address: 'http://cozy',
  key_help_url: '',
  uses_instance: true,
  key_hint: 'abcd',
  account: null,
  checked_at: null,
  updated_at: null,
  problem: null,
}

const COZY = {
  id: 'cozy',
  name: 'CozyVTT',
  sends: {
    map: {
      label: '',
      targets: { gm_campaign: { label: 'Campaign', required: true } },
      options: {},
    },
    token: {
      label: '',
      targets: { campaign: { label: 'Campaign', required: false } },
      options: {},
    },
    handout: {
      label: '',
      targets: { gm_campaign: { label: 'Campaign', required: true } },
      options: {},
    },
  },
  connections: [CONNECTED],
}

function open() {
  const onClose = vi.fn()
  render(
    <MemoryRouter>
      <CampaignSendDialog campaignId="camp" campaignName="Dragon Heist" onClose={onClose} />
    </MemoryRouter>
  )
  return onClose
}

beforeEach(() => {
  vi.clearAllMocks()
  setConnectors(null)
  api.list.mockResolvedValue({ connectors: [COZY] })
  api.targets.mockImplementation((_id: string, name: string) =>
    Promise.resolve({
      items:
        name === 'gm_campaign'
          ? [{ id: 'gm', name: 'Run by me', detail: null }]
          : [
              { id: 'gm', name: 'Run by me', detail: 'GM' },
              { id: 'pl', name: 'Played in', detail: 'PLAYER' },
            ],
    })
  )
  api.send.mockResolvedValue({ updated: false, remote_id: null, link: null })
  campaignsApi.listResources.mockResolvedValue([
    { resource_type: 'map', resource_id: 'm1', name: 'Cave' },
    { resource_type: 'token', resource_id: 't1', name: 'Orc' },
    { resource_type: 'book', resource_id: 'b1', name: 'Rules' },
    { resource_type: 'audio', resource_id: 'a1', name: 'Rain' },
  ])
  campaignsApi.listWikiPages.mockResolvedValue([
    { id: 'p1', title: 'Letter', slug: 'letter', visibility: 'group' },
    { id: 'p2', title: 'Villain plans', slug: 'plans', visibility: 'gm' },
    { id: 'p3', title: 'For Mira', slug: 'mira', visibility: 'members' },
  ])
})

describe('CampaignSendDialog', () => {
  it('lists only what the service takes, all chosen', async () => {
    open()
    const list = await screen.findByRole('group', { name: 'What to send' })
    const boxes = within(list).getAllByRole('checkbox')
    expect(boxes).toHaveLength(3)
    expect(boxes.every((b) => (b as HTMLInputElement).checked)).toBe(true)
    expect(within(list).queryByText('Rules')).not.toBeInTheDocument()
    expect(within(list).queryByText('Rain')).not.toBeInTheDocument()
    // Pages only some can read never go as a handout for everyone.
    expect(within(list).queryByText('Villain plans')).not.toBeInTheDocument()
    expect(within(list).queryByText('For Mira')).not.toBeInTheDocument()
    expect(screen.getByText(/Only pages everyone in this campaign can read/)).toBeInTheDocument()
    // Targets with one label are one choice, merged by id.
    const select = await screen.findByLabelText('Campaign')
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3))
  })

  it('sends each to the campaign picked', async () => {
    open()
    await userEvent.selectOptions(await screen.findByLabelText('Campaign'), 'gm')
    await userEvent.click(screen.getByRole('button', { name: 'Send 3 to CozyVTT' }))
    await screen.findByText('3 sent, 0 not sent.')
    expect(api.send).toHaveBeenCalledWith({ kind: 'map', id: 'm1', campaignId: 'camp' }, 'cozy', {
      targets: { gm_campaign: 'gm' },
      options: {},
      connection_id: 'c-server',
    })
    expect(api.send).toHaveBeenCalledWith({ kind: 'token', id: 't1', campaignId: 'camp' }, 'cozy', {
      targets: { campaign: 'gm' },
      options: {},
      connection_id: 'c-server',
    })
    expect(api.send).toHaveBeenCalledWith(
      { kind: 'handout', id: 'p1', campaignId: 'camp' },
      'cozy',
      {
        targets: { gm_campaign: 'gm' },
        options: {},
        connection_id: 'c-server',
      }
    )
  })

  it('skips what cannot go where you picked, and goes on', async () => {
    api.send.mockResolvedValueOnce({ updated: true, remote_id: null, link: null })
    open()
    await userEvent.selectOptions(await screen.findByLabelText('Campaign'), 'pl')
    await userEvent.click(screen.getByRole('button', { name: 'Send 3 to CozyVTT' }))
    await screen.findByText('1 sent, 2 not sent.')
    // Only the token can go to a campaign you play in.
    expect(api.send).toHaveBeenCalledTimes(1)
    expect(screen.getAllByText(/Can't go there/)).toHaveLength(2)
    expect(screen.getByText('Updated')).toBeInTheDocument()
  })

  it('reports a failure and sends the rest', async () => {
    api.send.mockRejectedValueOnce(new Error('Too large'))
    open()
    await userEvent.selectOptions(await screen.findByLabelText('Campaign'), 'gm')
    await userEvent.click(screen.getByRole('button', { name: 'Send 3 to CozyVTT' }))
    await screen.findByText('2 sent, 1 not sent.')
    expect(screen.getByText(/Too large/)).toBeInTheDocument()
  })

  it('sends only what stays ticked', async () => {
    open()
    const list = await screen.findByRole('group', { name: 'What to send' })
    await userEvent.click(within(list).getByRole('checkbox', { name: /Cave/ }))
    await userEvent.click(within(list).getByRole('checkbox', { name: /Letter/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Send 1 to CozyVTT' }))
    await waitFor(() => expect(api.send).toHaveBeenCalledTimes(1))
    await userEvent.click(within(list).getByRole('checkbox', { name: /Orc/ }))
    expect(screen.getByRole('button', { name: 'Send 0 to CozyVTT' })).toBeDisabled()
  })

  it('needs a connection first', async () => {
    api.list.mockResolvedValue({ connectors: [{ ...COZY, connections: [] }] })
    const onClose = open()
    const link = await screen.findByRole('link', { name: 'Open settings' })
    await userEvent.click(link)
    expect(onClose).toHaveBeenCalled()
  })

  it('says when there is nothing to send', async () => {
    campaignsApi.listResources.mockResolvedValue([])
    campaignsApi.listWikiPages.mockResolvedValue([])
    open()
    expect(
      await screen.findByText('Nothing in this campaign can be sent to CozyVTT.')
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send 0 to CozyVTT' })).toBeDisabled()
  })

  it('says when the campaign cannot be read', async () => {
    campaignsApi.listResources.mockRejectedValue(new Error('down'))
    open()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load')
  })

  it('lets you pick between services', async () => {
    api.list.mockResolvedValue({ connectors: [COZY, { ...COZY, id: 'b', name: 'Other' }] })
    open()
    await userEvent.selectOptions(await screen.findByLabelText('Send to'), 'b:c-server')
    await waitFor(() => expect(api.targets).toHaveBeenCalledWith('b', 'gm_campaign', 'c-server'))
  })

  it('offers each working server, and leaves out one that needs fixing', async () => {
    const own = { ...CONNECTED, id: 'c-own', label: 'Friday', uses_instance: false }
    const broken = {
      ...CONNECTED,
      id: 'c-old',
      label: 'Old',
      uses_instance: false,
      problem: 'own_address_off',
    }
    api.list.mockResolvedValue({ connectors: [{ ...COZY, connections: [CONNECTED, own, broken] }] })
    open()
    const picker = await screen.findByLabelText('Send to')
    expect(
      within(picker)
        .getAllByRole('option')
        .map((o) => o.textContent)
    ).toEqual(["CozyVTT (this server's)", 'CozyVTT (Friday)'])
    await userEvent.selectOptions(picker, 'cozy:c-own')
    await waitFor(() => expect(api.targets).toHaveBeenCalledWith('cozy', 'gm_campaign', 'c-own'))
  })

  it('closes', async () => {
    const onClose = open()
    await screen.findByRole('group', { name: 'What to send' })
    await userEvent.click(screen.getAllByRole('button', { name: 'Close' })[0])
    await userEvent.click(screen.getByRole('dialog'))
    expect(onClose).toHaveBeenCalledTimes(2)
  })
})
