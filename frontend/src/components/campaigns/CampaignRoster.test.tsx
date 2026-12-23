import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import CampaignRoster, { type CampaignRosterProps } from './CampaignRoster'
import { campaigns as campaignsApi } from '../../api'

vi.mock('../../api', () => ({
  campaigns: {
    removeMember: vi.fn(),
    updateMember: vi.fn(),
    setMemberRole: vi.fn(),
    transfer: vi.fn(),
    setCharacterName: vi.fn(),
    memberTokenUrl: () => '/token',
    memberArtUrl: () => '/art',
    memberSheetUrl: () => '/sheet',
  },
}))
vi.mock('./InvitePanel', () => ({
  default: ({ canInviteGms, onInvited }: { canInviteGms?: boolean; onInvited: () => void }) => (
    <button onClick={onInvited}>{`invite, gms: ${String(canInviteGms)}`}</button>
  ),
}))
vi.mock('./GuestPanel', () => ({ default: () => <div>guest panel</div> }))

const campaigns = campaignsApi as unknown as Record<string, Mock>

const person = (user_id: string, over = {}) => ({
  id: `m-${user_id}`,
  user_id,
  username: user_id,
  display_name: null,
  character_name: null,
  status: 'accepted',
  role: 'player',
  is_owner: false,
  is_guest: false,
  can_own: true,
  ...over,
})

const PEOPLE = [
  person('olive', { id: null, role: 'gm', is_owner: true }),
  person('dana', { role: 'gm' }),
  person('bob'),
  person('newbie', { status: 'invited', can_own: false }),
  person('wanderer', { is_guest: true, can_own: false }),
]

const setup = (over: Partial<CampaignRosterProps> = {}, campaignOver = {}) => {
  const onChanged = vi.fn()
  const campaign = {
    id: 'c1',
    name: 'The Marches',
    viewer_is_owner: true,
    gms: [
      { user_id: 'olive', display_name: 'olive' },
      { user_id: 'dana', display_name: 'dana' },
    ],
    members: PEOPLE,
    ...campaignOver,
  } as unknown as CampaignRosterProps['campaign']
  render(
    <MemoryRouter>
      <CampaignRoster
        campaign={campaign}
        viewerId="olive"
        canManage
        canAddPeople
        guestAccess
        runAction={(action) => action()}
        onChanged={onChanged}
        {...over}
      />
    </MemoryRouter>
  )
  return { onChanged }
}

const openMenu = async (name: string) => {
  await userEvent.click(screen.getByRole('button', { name: `Change ${name}'s role` }))
  return screen.getByRole('menu')
}

let confirmed: Mock
beforeEach(() => {
  vi.clearAllMocks()
  confirmed = vi.fn(() => true)
  vi.stubGlobal('confirm', confirmed)
  Object.values(campaigns).forEach((fn) => fn.mockResolvedValue?.({}))
})
afterEach(() => vi.unstubAllGlobals())

describe('CampaignRoster', () => {
  it('says there are no players yet at a table of many GMs, but not while searching', async () => {
    const gms = Array.from({ length: 9 }, (_, i) => person(`gm${i}`, { role: 'gm' }))
    setup({}, { members: gms })
    expect(screen.getByRole('region', { name: 'Players' })).toHaveTextContent('Players (0)')
    await userEvent.type(screen.getByPlaceholderText(/search people/i), 'gm3')
    expect(screen.queryByRole('region', { name: 'Players' })).not.toBeInTheDocument()
  })

  it('lists the GMs, the players and the guests apart', () => {
    setup()
    const gms = screen.getByRole('region', { name: 'Game Masters' })
    expect(within(gms).getAllByRole('listitem')).toHaveLength(2)
    expect(within(gms).getByText('Owner')).toBeInTheDocument()
    const players = screen.getByRole('region', { name: 'Players' })
    expect(within(players).getByText('bob')).toBeInTheDocument()
    expect(within(players).queryByText('dana')).toBeNull()
    expect(screen.getByRole('region', { name: 'Guests' })).toHaveTextContent('wanderer')
  })

  it('says when there are no players yet, and does not tell an only GM apart', () => {
    setup({}, { members: [PEOPLE[0]], gms: [{ user_id: 'olive', display_name: 'olive' }] })
    expect(screen.getByRole('region', { name: 'Game Master' })).toBeInTheDocument()
    expect(screen.getByText(/No members yet/)).toBeInTheDocument()
    expect(screen.queryByText('Owner')).toBeNull()
  })

  it('lets the owner make a player a GM, and back', async () => {
    const { onChanged } = setup()
    await userEvent.click(
      within(await openMenu('bob')).getByRole('menuitem', { name: 'Make a GM' })
    )
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1))
    expect(campaigns.setMemberRole).toHaveBeenLastCalledWith('c1', 'bob', 'gm')
    expect(confirmed.mock.calls[0][0]).toMatch(/Make bob a GM/)

    const menu = await openMenu('dana')
    await userEvent.click(within(menu).getByRole('menuitem', { name: 'Make a player' }))
    await waitFor(() =>
      expect(campaigns.setMemberRole).toHaveBeenLastCalledWith('c1', 'dana', 'player')
    )
  })

  it('hands the campaign over once confirmed', async () => {
    setup()
    confirmed.mockReturnValueOnce(false)
    const handOver = { name: 'Hand over the campaign' }
    await userEvent.click(within(await openMenu('dana')).getByRole('menuitem', handOver))
    expect(campaigns.transfer).not.toHaveBeenCalled()
    await userEvent.click(within(await openMenu('dana')).getByRole('menuitem', handOver))
    expect(campaigns.transfer).toHaveBeenCalledWith('c1', 'dana')
    expect(confirmed).toHaveBeenLastCalledWith(expect.stringMatching(/"The Marches" over to dana/))
  })

  it('says why somebody can’t be handed the campaign', async () => {
    setup()
    const item = within(await openMenu('newbie')).getByRole('menuitem', { name: /Hand over/ })
    expect(item).toHaveAttribute('aria-disabled', 'true')
    expect(item).toHaveTextContent(/need to have joined/)
    await userEvent.click(item)
    expect(campaigns.transfer).not.toHaveBeenCalled()
  })

  it('closes the menu on Escape and on a click elsewhere', async () => {
    setup()
    await openMenu('bob')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).toBeNull()
    await openMenu('bob')
    await userEvent.click(document.body)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('gives neither the owner nor a guest a role to change', () => {
    setup()
    expect(screen.queryByRole('button', { name: "Change olive's role" })).toBeNull()
    expect(screen.queryByRole('button', { name: "Change wanderer's role" })).toBeNull()
  })

  it('leaves roles, and removing a GM, to the owner', () => {
    setup({ viewerId: 'dana' }, { viewer_is_owner: false })
    expect(screen.queryByRole('button', { name: /'s role/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Remove olive/ })).toBeNull()
    expect(screen.getByRole('button', { name: /Remove bob/ })).toBeInTheDocument()
  })

  it('removes a member once confirmed, by name', async () => {
    const { onChanged } = setup()
    await userEvent.click(screen.getByRole('button', { name: /Remove dana/ }))
    expect(confirmed.mock.calls[0][0]).toContain('dana')
    expect(campaigns.removeMember).toHaveBeenCalledWith('c1', 'dana')
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
  })

  it('keeps the invite panel open after an invitation, and shows one panel at a time', async () => {
    const { onChanged } = setup()
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }))
    await userEvent.click(screen.getByText('invite, gms: true'))
    expect(onChanged).toHaveBeenCalled()
    expect(screen.getByText('invite, gms: true')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Guests' }))
    expect(screen.getByText('guest panel')).toBeInTheDocument()
    expect(screen.queryByText('invite, gms: true')).toBeNull()
  })

  it('offers nothing to change to a player', () => {
    setup({ viewerId: 'bob', canManage: false, canAddPeople: false }, { viewer_is_owner: false })
    expect(screen.queryByRole('button', { name: /Invite|Guests|Remove|role/ })).toBeNull()
  })

  it('finds somebody among fifty, by character or name', async () => {
    const crowd = Array.from({ length: 50 }, (_, i) =>
      person(`player${i}`, { character_name: i === 33 ? 'Vex' : null })
    )
    setup({}, { members: [...PEOPLE, ...crowd] })
    const search = screen.getByRole('textbox', { name: 'Search people…' })
    await userEvent.type(search, 'vex')
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
    expect(screen.getByText('player33', { exact: false })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Game Masters' })).toBeNull()
    await userEvent.clear(search)
    await userEvent.type(search, 'nobody')
    expect(screen.getByText('Nobody matches.')).toBeInTheDocument()
    expect(screen.queryByText(/No members yet/)).toBeNull()
  })
})
