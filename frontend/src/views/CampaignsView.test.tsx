import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import CampaignsView from './CampaignsView'

vi.mock('../api', () => ({
  campaigns: {
    list: vi.fn(),
    updateMember: vi.fn(),
  },
}))

let mockUser: { id: string; role: string; campaign_access?: boolean } = {
  id: 'user1',
  role: 'player',
}
vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: mockUser }),
}))

// Stub the editor so we can assert it opens without pulling in its full tree.
vi.mock('../components/campaigns/CampaignEditor', () => ({
  default: ({
    onClose,
    onSaved,
  }: {
    onClose: () => void
    onSaved: (campaign: { id: string }) => void
  }) => (
    <div>
      <div>campaign-editor</div>
      <button onClick={onClose}>editor-close</button>
      <button onClick={() => onSaved({ id: 'new-c' })}>editor-save</button>
    </div>
  ),
}))

import { campaigns } from '../api'
const mockCampaigns = campaigns as unknown as Record<keyof typeof campaigns, Mock>

// Campaign owned by the current user
const ownedGmCampaign = {
  id: 'c1',
  name: 'Lost Mines',
  description: null,
  is_gm_campaign: true,
  viewer_is_gm: true,
  gms: [{ user_id: 'user1', display_name: 'Alice' }],
  labels: [] as string[],
  gm_title: 'Dungeon Master',
  members: [{ user_id: 'user1', status: 'accepted' }],
  invitation_status: null,
  parent_campaign_id: null,
}

// Campaign owned by another user — current user is a member
const joinedGmCampaign = {
  id: 'c2',
  name: 'Dragon Heist',
  description: null,
  is_gm_campaign: true,
  viewer_is_gm: false,
  gms: [{ user_id: 'gm_user', display_name: 'Bob' }],
  labels: [] as string[],
  gm_title: 'Dungeon Master',
  members: [{ user_id: 'user1', status: 'accepted' }],
  invitation_status: 'accepted',
  parent_campaign_id: null,
}

function renderView() {
  return render(
    <MemoryRouter>
      <CampaignsView />
    </MemoryRouter>
  )
}

describe('CampaignsView', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    mockUser = { id: 'user1', role: 'player' }
  })

  it('shows GM campaign name when user is the campaign owner', async () => {
    mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
    renderView()
    await waitFor(() => expect(screen.getByText('Lost Mines')).toBeTruthy())
  })

  it('shows the GM title for owned campaigns', async () => {
    mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
    renderView()
    await waitFor(() => screen.getByText('Lost Mines'))
    expect(screen.getByText('Dungeon Master')).toBeTruthy()
  })

  it('shows joined campaign under Joined Campaigns section', async () => {
    mockCampaigns.list.mockResolvedValue([joinedGmCampaign])
    renderView()
    await waitFor(() => screen.getByText('Dragon Heist'))
    expect(screen.getByText('Joined Campaigns')).toBeTruthy()
  })

  it('shows owner display name for joined campaigns', async () => {
    mockCampaigns.list.mockResolvedValue([joinedGmCampaign])
    renderView()
    await waitFor(() => screen.getByText('Dragon Heist'))
    expect(screen.getByText(/GM: Bob/)).toBeTruthy()
  })

  it('names every GM, and counts them once there are many', async () => {
    const gms = ['Bob', 'Dana', 'Eve', 'Finn'].map((n) => ({ user_id: n, display_name: n }))
    mockCampaigns.list.mockResolvedValue([
      { ...joinedGmCampaign, gms: gms.slice(0, 3) },
      { ...joinedGmCampaign, id: 'c9', name: 'West Marches', gms },
    ])
    renderView()
    expect(await screen.findByText('GMs: Bob, Dana, Eve')).toBeInTheDocument()
    expect(screen.getByText('GMs: Bob, Dana and 2 more')).toBeInTheDocument()
  })

  it('files a campaign the viewer co-runs under GM Campaigns', async () => {
    mockCampaigns.list.mockResolvedValue([{ ...joinedGmCampaign, viewer_is_gm: true }])
    renderView()
    expect(await screen.findByText('GM Campaigns')).toBeInTheDocument()
    expect(screen.queryByText('Joined Campaigns')).toBeNull()
  })

  it('filters by the labels in use', async () => {
    mockCampaigns.list.mockResolvedValue([
      { ...ownedGmCampaign, labels: ['online', 'west_marches', 'from_a_newer_server'] },
      { ...joinedGmCampaign, labels: ['online', 'solo'] },
    ])
    renderView()
    const filter = await screen.findByRole('group', { name: 'Filter by label' })
    expect(within(filter).getAllByRole('button')).toHaveLength(3)

    fireEvent.click(within(filter).getByRole('button', { name: 'West Marches' }))
    expect(screen.getByText('Lost Mines')).toBeInTheDocument()
    expect(screen.queryByText('Dragon Heist')).toBeNull()

    fireEvent.click(within(filter).getByRole('button', { name: 'Solo' }))
    expect(screen.getByText('No campaigns with these labels.')).toBeInTheDocument()

    fireEvent.click(within(filter).getByRole('button', { name: 'West Marches' }))
    fireEvent.click(within(filter).getByRole('button', { name: 'Solo' }))
    expect(screen.getByText('Dragon Heist')).toBeInTheDocument()
  })

  it('offers no filter when no campaign has a label', async () => {
    mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
    renderView()
    await screen.findByText('Lost Mines')
    expect(screen.queryByRole('group', { name: 'Filter by label' })).toBeNull()
  })

  it('shows pending invitations section when there are invites', async () => {
    const invite = {
      ...joinedGmCampaign,
      id: 'c3',
      name: 'Curse of Strahd',
      invitation_status: 'invited',
    }
    mockCampaigns.list.mockResolvedValue([invite])
    renderView()
    await waitFor(() => screen.getByText('Curse of Strahd'))
    expect(screen.getByText('Invitations')).toBeTruthy()
    expect(screen.getByText('Accept')).toBeTruthy()
    expect(screen.getByText('Decline')).toBeTruthy()
  })

  it('calls updateMember with accepted when Accept is clicked', async () => {
    const invite = {
      ...joinedGmCampaign,
      id: 'c3',
      name: 'Curse of Strahd',
      invitation_status: 'invited',
    }
    mockCampaigns.list.mockResolvedValueOnce([invite]).mockResolvedValueOnce([])
    mockCampaigns.updateMember.mockResolvedValue({})
    renderView()
    await waitFor(() => screen.getByText('Accept'))
    fireEvent.click(screen.getByText('Accept'))
    await waitFor(() =>
      expect(campaigns.updateMember).toHaveBeenCalledWith('c3', 'user1', 'accepted')
    )
  })

  it('says so and keeps the invite when answering it fails', async () => {
    const invite = {
      ...joinedGmCampaign,
      id: 'c3',
      name: 'Curse of Strahd',
      invitation_status: 'invited',
    }
    mockCampaigns.list.mockResolvedValue([invite])
    mockCampaigns.updateMember.mockRejectedValue(new Error('invite expired'))
    const changed = vi.fn()
    window.addEventListener('grimoire:campaigns-changed', changed)
    renderView()
    fireEvent.click(await screen.findByText('Accept'))
    expect(await screen.findByRole('alert')).toHaveTextContent('invite expired')
    expect(screen.getByText('Accept')).toBeTruthy()
    expect(mockCampaigns.list).toHaveBeenCalledTimes(1)
    expect(changed).not.toHaveBeenCalled()
    window.removeEventListener('grimoire:campaigns-changed', changed)
  })

  it('shows empty state when there are no campaigns', async () => {
    mockCampaigns.list.mockResolvedValue([])
    renderView()
    await waitFor(() => expect(screen.getByText('No campaigns yet')).toBeTruthy())
  })

  it('separates GM campaigns and personal campaigns into sections', async () => {
    const personal = {
      id: 'c4',
      name: 'My Solo Game',
      description: null,
      is_gm_campaign: false,
      viewer_is_gm: true,
      gms: [{ user_id: 'user1', display_name: 'Alice' }],
      labels: [] as string[],
      gm_title: null,
      members: [],
      invitation_status: null,
      parent_campaign_id: null,
    }
    mockCampaigns.list.mockResolvedValue([ownedGmCampaign, personal])
    renderView()
    await waitFor(() => screen.getByText('Lost Mines'))
    expect(screen.getByText('GM Campaigns')).toBeTruthy()
    expect(screen.getByText('Personal Campaigns')).toBeTruthy()
  })

  it('calls updateMember with declined when Decline is clicked', async () => {
    const invite = {
      ...joinedGmCampaign,
      id: 'c3',
      name: 'Curse of Strahd',
      description: 'A gothic horror campaign',
      invitation_status: 'invited',
    }
    mockCampaigns.list.mockResolvedValueOnce([invite]).mockResolvedValueOnce([])
    mockCampaigns.updateMember.mockResolvedValue({})
    renderView()
    await waitFor(() => screen.getByText('Decline'))
    // The invite row renders its description too.
    expect(screen.getByText('A gothic horror campaign')).toBeTruthy()
    fireEvent.click(screen.getByText('Decline'))
    await waitFor(() =>
      expect(campaigns.updateMember).toHaveBeenCalledWith('c3', 'user1', 'declined')
    )
  })

  it('shows an error message when the list request fails', async () => {
    mockCampaigns.list.mockRejectedValue(new Error('boom'))
    renderView()
    await waitFor(() => expect(screen.getByText('boom')).toBeTruthy())
  })

  it('opens the editor from the new-campaign button and closes it', async () => {
    mockCampaigns.list.mockResolvedValue([])
    renderView()
    await waitFor(() => screen.getByText('No campaigns yet'))
    fireEvent.click(screen.getByText(/new campaign/i))
    expect(screen.getByText('campaign-editor')).toBeTruthy()
    fireEvent.click(screen.getByText('editor-close'))
    await waitFor(() => expect(screen.queryByText('campaign-editor')).toBeNull())
  })

  it('navigates to the new campaign after the editor saves', async () => {
    mockCampaigns.list.mockResolvedValue([])
    renderView()
    await waitFor(() => screen.getByText('No campaigns yet'))
    fireEvent.click(screen.getByText(/new campaign/i))
    fireEvent.click(screen.getByText('editor-save'))
    await waitFor(() => expect(screen.queryByText('campaign-editor')).toBeNull())
  })

  it('hides the create button and shows a hint when access is disabled', async () => {
    mockUser = { id: 'user1', role: 'player', campaign_access: false }
    mockCampaigns.list.mockResolvedValue([])
    renderView()
    await waitFor(() => screen.getByText('No campaigns yet'))
    expect(screen.queryByText(/new campaign/i)).toBeNull()
    expect(screen.getByText(/access disabled/i)).toBeTruthy()
  })

  // Archived campaigns are excluded server-side, so the toggle refetches rather
  // than filtering the payload already in hand.
  describe('archived campaigns', () => {
    const archivedCampaign = {
      ...ownedGmCampaign,
      id: 'c9',
      name: 'Finished Game',
      is_archived: true,
    }

    it('requests active campaigns only by default', async () => {
      mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
      renderView()
      await waitFor(() => screen.getByText('Lost Mines'))
      expect(campaigns.list).toHaveBeenCalledWith(false)
    })

    it('refetches with archived included when the toggle is pressed', async () => {
      mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
      renderView()
      await waitFor(() => screen.getByText('Lost Mines'))
      fireEvent.click(screen.getByRole('button', { name: /archived/i }))
      await waitFor(() => expect(campaigns.list).toHaveBeenCalledWith(true))
    })

    it('reflects the toggle state with aria-pressed', async () => {
      mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
      renderView()
      await waitFor(() => screen.getByText('Lost Mines'))
      const toggle = screen.getByRole('button', { name: /archived/i })
      expect(toggle.getAttribute('aria-pressed')).toBe('false')
      fireEvent.click(toggle)
      await waitFor(() => expect(toggle.getAttribute('aria-pressed')).toBe('true'))
    })

    it('lists archived campaigns in their own section once toggled on', async () => {
      mockCampaigns.list.mockResolvedValue([ownedGmCampaign, archivedCampaign])
      renderView()
      await waitFor(() => screen.getByText('Lost Mines'))
      fireEvent.click(screen.getByRole('button', { name: /archived/i }))
      await waitFor(() => expect(screen.getByText('Finished Game')).toBeTruthy())
      expect(screen.getByText('Archived Campaigns')).toBeTruthy()
    })

    it('keeps archived campaigns out of the active sections', async () => {
      // Both are owned GM campaigns; only the active one belongs under that heading.
      mockCampaigns.list.mockResolvedValue([ownedGmCampaign, archivedCampaign])
      renderView()
      await waitFor(() => screen.getByText('Lost Mines'))
      fireEvent.click(screen.getByRole('button', { name: /archived/i }))
      await waitFor(() => screen.getByText('Finished Game'))
      const gmHeading = screen.getByText('GM Campaigns')
      const archivedHeading = screen.getByText('Archived Campaigns')
      // The archived card sits under the archived heading, not the GM one.
      expect(gmHeading.parentElement!.textContent).not.toContain('Finished Game')
      expect(archivedHeading.parentElement!.textContent).toContain('Finished Game')
    })

    it('does not render the archived section when the toggle is off', async () => {
      mockCampaigns.list.mockResolvedValue([ownedGmCampaign])
      renderView()
      await waitFor(() => screen.getByText('Lost Mines'))
      expect(screen.queryByText('Archived Campaigns')).toBeNull()
    })
  })

  it('names the page, and says which campaign each invite button answers', async () => {
    const invite = {
      ...joinedGmCampaign,
      id: 'c3',
      name: 'Curse of Strahd',
      invitation_status: 'invited',
    }
    mockCampaigns.list.mockResolvedValue([invite])
    renderView()
    await waitFor(() => screen.getByText('Curse of Strahd'))
    expect(screen.getByRole('heading', { level: 1, name: /campaigns/i })).toBeInTheDocument()
    expect(document.title).toMatch(/ - Grimoire$/)
    expect(
      screen.getByRole('button', { name: 'Accept the invitation to Curse of Strahd' })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Decline the invitation to Curse of Strahd' })
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: /invitations/i })).toBeInTheDocument()
  })

  it('lists the campaigns of each section', async () => {
    mockCampaigns.list.mockResolvedValue([joinedGmCampaign])
    renderView()
    await waitFor(() => screen.getByText(joinedGmCampaign.name))
    expect(screen.getAllByRole('list').length).toBeGreaterThan(0)
    expect(screen.getAllByRole('listitem').length).toBeGreaterThan(0)
  })

  it('says a load failure as an alert', async () => {
    mockCampaigns.list.mockRejectedValue(new Error('Server down'))
    renderView()
    expect(await screen.findByRole('alert')).toHaveTextContent('Server down')
  })
})
