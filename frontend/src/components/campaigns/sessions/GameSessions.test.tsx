import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import type { Schema } from '../../../api'
import { campaigns as campaignsApi } from '../../../api'
import { installLive, sayHello, tell, uninstallLive } from '../../../test/fakeLive'
import { USER_TZ } from '../_scheduleShared'
import GameSessions from './GameSessions'
import type { GameSession } from './sessionWhen'

const navigate = vi.fn()
vi.mock('react-router-dom', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router-dom')>()),
  useNavigate: () => navigate,
}))
vi.mock('../../../api', () => ({
  campaigns: {
    listGameSessions: vi.fn(),
    createGameSession: vi.fn(),
    updateGameSession: vi.fn(),
    deleteGameSession: vi.fn(),
    joinGameSession: vi.fn(),
    leaveGameSession: vi.fn(),
    choosePlayers: vi.fn(),
    recordAttendance: vi.fn(),
    startSessionReport: vi.fn(),
    getAvailabilityOn: vi.fn(),
    wikiTitles: vi.fn(),
  },
}))
const api = campaignsApi as unknown as Record<string, Mock>

type Player = GameSession['players'][number]
const player = (user_id: string, over: Partial<Player> = {}): Player => ({
  user_id,
  name: user_id,
  signed_up: true,
  waiting: false,
  attended: false,
  ...over,
})
const session = (over: Partial<GameSession> = {}): GameSession => ({
  id: 's1',
  title: 'The Sunken Keep',
  details: '',
  status: 'proposed',
  session_date: null,
  time_local: null,
  timezone: null,
  starts_at: null,
  seats: null,
  gm: null,
  created_by: { user_id: 'bob', name: 'bob' },
  players: [],
  reports: [],
  can_edit: false,
  can_report: false,
  ...over,
})
const scheduled = (over: Partial<GameSession> = {}) =>
  session({
    status: 'scheduled',
    session_date: '2099-05-04',
    gm: { user_id: 'olive', name: 'olive' },
    ...over,
  })

const member = (user_id: string, over = {}) => ({
  user_id,
  username: user_id,
  display_name: null,
  status: 'accepted',
  role: 'player',
  character_name: null,
  ...over,
})
const campaign = (extra: string[] = []) =>
  ({
    id: 'c1',
    gms: [
      { user_id: 'olive', display_name: 'olive' },
      { user_id: 'dana', display_name: 'dana' },
    ],
    members: [
      member('olive', { role: 'gm', character_name: 'Game Master' }),
      member('dana', { role: 'gm' }),
      member('bob', { character_name: 'Rook' }),
      member('cho'),
      member('newbie', { status: 'invited' }),
      ...extra.map((id) => member(id)),
    ],
  }) as unknown as Schema<'CampaignOut'>

const lists = (open: GameSession[], past: GameSession[] = [], total?: number) =>
  api.listGameSessions.mockImplementation((_id: string, state: string, offset: number) =>
    Promise.resolve(
      state === 'open'
        ? { sessions: open, total: open.length }
        : { sessions: past.slice(offset), total: total ?? past.length }
    )
  )

const show = async (viewerId: 'olive' | 'bob', { canTakePart = true, table = campaign() } = {}) => {
  const user = userEvent.setup()
  render(
    <MemoryRouter>
      <GameSessions
        campaign={table}
        viewerId={viewerId}
        canTakePart={canTakePart}
        canManage={canTakePart && viewerId === 'olive'}
      />
    </MemoryRouter>
  )
  await waitFor(() => expect(api.listGameSessions).toHaveBeenCalled())
  return user
}
const card = (name = 'The Sunken Keep') => screen.findByRole('article', { name })
const menu = async (user: ReturnType<typeof userEvent.setup>, item: string) => {
  await user.click(await screen.findByRole('button', { name: /^Actions for/ }))
  await user.click(screen.getByRole('menuitem', { name: item }))
}

beforeEach(() => {
  vi.clearAllMocks()
  lists([])
  for (const name of Object.keys(api)) {
    if (name !== 'listGameSessions') api[name].mockResolvedValue({})
  }
  api.getAvailabilityOn.mockResolvedValue({ session_date: '', answers: [] })
  api.wikiTitles.mockResolvedValue([])
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})
afterEach(() => vi.restoreAllMocks())

describe('what a player sees and does', () => {
  it('proposes a session, signed up for it, and has no say in its GM', async () => {
    const user = await show('bob')
    expect(await screen.findByText(/^Nothing planned yet/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record a session' })).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Propose a session' }))
    const dialog = screen.getByRole('dialog', { name: 'Propose a session' })
    expect(within(dialog).queryByLabelText('GM')).toBeNull()
    expect(within(dialog).queryByLabelText('Schedule it now')).toBeNull()
    await user.type(within(dialog).getByLabelText('Where to?'), ' The Keep ')
    await user.type(within(dialog).getByLabelText('Player seats'), '4')
    await user.click(within(dialog).getByRole('button', { name: 'Propose' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(api.createGameSession).toHaveBeenCalledWith('c1', {
      title: 'The Keep',
      details: '',
      seats: 4,
      session_date: null,
      time_local: null,
      timezone: null,
      join: true,
      status: 'proposed',
    })
  })

  it('signs up and drops out, and is told where they stand', async () => {
    lists([session({ players: [player('cho')] })])
    const user = await show('bob')
    await user.click(within(await card()).getByRole('button', { name: 'Sign up' }))
    expect(api.joinGameSession).toHaveBeenCalledWith('c1', 's1', 'bob')

    lists([session({ seats: 1, players: [player('cho'), player('bob', { waiting: true })] })])
    act(() => undefined)
    await user.click(screen.getByRole('button', { name: 'Past' }))
    await user.click(screen.getByRole('button', { name: 'Coming up' }))
    expect(await screen.findByText("You're on the waiting list")).toBeInTheDocument()
    expect(screen.getByText('Signed up (1 of 1):')).toBeInTheDocument()
    expect(screen.getByText('Waiting list (1):')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Drop out' }))
    expect(api.leaveGameSession).toHaveBeenCalledWith('c1', 's1', 'bob')
  })

  it('joins the waiting list of a full one', async () => {
    lists([session({ seats: 1, players: [player('cho')] })])
    await show('bob')
    expect(await screen.findByRole('button', { name: 'Join the waiting list' })).toBeEnabled()
  })

  it('changes and withdraws their own proposal, and nobody else’s', async () => {
    lists([session({ can_edit: true }), session({ id: 's2', title: 'Elsewhere' })])
    const user = await show('bob')
    await card()
    expect(screen.queryByRole('button', { name: 'Actions for Elsewhere' })).toBeNull()
    await menu(user, 'Edit')
    const dialog = screen.getByRole('dialog', { name: 'Edit session' })
    await user.type(within(dialog).getByLabelText("What's the plan?"), 'Bring rope')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    // The date it did not touch is not sent.
    expect(api.updateGameSession).toHaveBeenCalledWith('c1', 's1', {
      title: 'The Sunken Keep',
      details: 'Bring rope',
      seats: null,
    })
    await menu(user, 'Withdraw')
    expect(api.deleteGameSession).toHaveBeenCalledWith('c1', 's1')
  })

  it('writes a report on one they were at, which opens to be written', async () => {
    const reports = [{ page_id: 'p1', title: 'The Keep - 2026-01-02', author_name: 'cho' }]
    lists(
      [],
      [
        scheduled({
          status: 'played',
          can_report: true,
          reports,
          players: [
            player('bob', { attended: true }),
            player('cho'),
            player('late', { waiting: true }),
          ],
        }),
      ]
    )
    api.startSessionReport.mockResolvedValue({ page_id: 'new' })
    const user = await show('bob')
    await user.click(await screen.findByRole('button', { name: 'Past' }))
    const item = await card()
    expect(within(item).getByText('Who came (1):')).toBeInTheDocument()
    // Somebody still waiting for a seat did not stay away.
    expect(within(item).getByText("Signed up but didn't come (1):")).toBeInTheDocument()
    expect(
      within(item).getByRole('link', { name: 'The Keep - 2026-01-02, by cho' })
    ).toHaveAttribute('href', '/campaigns/c1/notes?note=p1')
    await user.click(within(item).getByRole('button', { name: 'Write a report' }))
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('/campaigns/c1/notes?note=new', {
        state: { editNote: 'new' },
      })
    )
  })

  it('only reads when the campaign can’t be changed', async () => {
    lists([session({ can_edit: true })])
    await show('bob', { canTakePart: false })
    await card()
    expect(screen.queryByRole('button', { name: 'Propose a session' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sign up' })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Actions for/ })).toBeNull()
  })

  it('follows a note linked from the plan', async () => {
    api.wikiTitles.mockResolvedValue([{ id: 'n1', title: 'Homestead', slug: 'homestead' }])
    lists([session({ details: 'Past [[Homestead]]' })])
    const user = await show('bob')
    await user.click(await screen.findByRole('link', { name: 'Homestead' }))
    expect(navigate).toHaveBeenCalledWith('/campaigns/c1/notes?note=n1')
  })

  it('folds away a long list of names', async () => {
    lists([session({ players: Array.from({ length: 12 }, (_, i) => player(`p${i}`)) })])
    const user = await show('bob')
    const item = await card()
    expect(within(item).queryByText('p11')).toBeNull()
    await user.click(within(item).getByRole('button', { name: 'and 4 more' }))
    expect(within(item).getByText('p11')).toBeInTheDocument()
    await user.click(within(item).getByRole('button', { name: 'Show fewer' }))
    expect(within(item).queryByText('p11')).toBeNull()
  })
})

describe('what a GM does', () => {
  it('schedules a proposal, by default as its GM', async () => {
    lists([session({ can_edit: true })])
    const user = await show('olive')
    await menu(user, 'Schedule')
    const dialog = screen.getByRole('dialog', { name: 'Schedule session' })
    expect(within(dialog).getByLabelText('GM')).toHaveValue('olive')
    const date = within(dialog).getByLabelText('Date')
    expect(date).toBeRequired()
    await user.type(date, '2099-05-04')
    await user.type(within(dialog).getByLabelText(/^Start time/), '19:30')
    await user.click(within(dialog).getByRole('button', { name: 'Schedule' }))
    await waitFor(() =>
      expect(api.updateGameSession).toHaveBeenCalledWith(
        'c1',
        's1',
        expect.objectContaining({
          status: 'scheduled',
          gm_id: 'olive',
          session_date: '2099-05-04',
          time_local: '19:30',
          timezone: USER_TZ,
        })
      )
    )
  })

  it('puts a new one straight on the calendar, not as one of its players', async () => {
    const user = await show('olive')
    await user.click(await screen.findByRole('button', { name: 'Propose a session' }))
    const dialog = screen.getByRole('dialog')
    await user.type(within(dialog).getByLabelText('Where to?'), 'The Mill')
    await user.click(within(dialog).getByLabelText('Sign me up too'))
    await user.selectOptions(within(dialog).getByLabelText('GM'), 'olive')
    expect(within(dialog).getByLabelText('Sign me up too')).toBeDisabled()
    await user.click(within(dialog).getByLabelText('Schedule it now'))
    await user.type(within(dialog).getByLabelText('Date'), '2099-05-04')
    await user.click(within(dialog).getByRole('button', { name: 'Schedule' }))
    await waitFor(() =>
      expect(api.createGameSession).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({ status: 'scheduled', gm_id: 'olive', join: false })
      )
    )
  })

  it('keeps what was typed when saving fails', async () => {
    api.createGameSession.mockRejectedValue(new Error('No room'))
    const user = await show('olive')
    await user.click(await screen.findByRole('button', { name: 'Propose a session' }))
    await user.type(screen.getByLabelText('Where to?'), 'The Mill')
    await user.click(screen.getByRole('button', { name: 'Propose' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('No room')
    expect(screen.getByLabelText('Where to?')).toHaveValue('The Mill')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('records who came to one whose day has passed', async () => {
    lists([
      scheduled({
        session_date: '2020-05-04',
        gm: { user_id: 'gone', name: 'Former GM' },
        players: [player('bob', { character_name: 'Rook' }), player('cho', { waiting: true })],
      }),
    ])
    const user = await show('olive')
    await user.click(await screen.findByRole('button', { name: 'Record who came' }))
    const dialog = screen.getByRole('dialog', { name: 'Who came to The Sunken Keep?' })
    // Those with a seat are ticked, and a GM who has left stays on the record.
    expect(within(dialog).getByLabelText(/^bob \(Rook\)/)).toBeChecked()
    expect(within(dialog).getByLabelText(/^cho/)).not.toBeChecked()
    expect(within(dialog).queryByLabelText(/^newbie/)).toBeNull()
    expect(within(dialog).getByLabelText('GM')).toHaveValue('gone')
    await user.selectOptions(within(dialog).getByLabelText('GM'), 'dana')
    expect(within(dialog).queryByLabelText(/^dana/)).toBeNull()
    await user.click(within(dialog).getByLabelText(/^cho/))
    expect(within(dialog).getByText('2 chosen')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.recordAttendance).toHaveBeenCalledWith('c1', 's1', {
        user_ids: ['bob', 'cho'],
        gm_id: 'dana',
      })
    )
    // It is among the past ones now.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Past' })).toHaveAttribute('aria-pressed', 'true')
    )
  })

  it('records one from the regular schedule, starting from who could make it', async () => {
    api.getAvailabilityOn.mockResolvedValue({
      session_date: '',
      answers: [
        { user_id: 'bob', status: 'available' },
        { user_id: 'cho', status: 'unavailable' },
        { user_id: 'left-since', status: 'available' },
      ],
    })
    const user = await show('olive')
    await user.click(await screen.findByRole('button', { name: 'Record a session' }))
    const dialog = screen.getByRole('dialog', { name: 'Record a session' })
    await waitFor(() => expect(within(dialog).getByLabelText(/^bob/)).toBeChecked())
    expect(within(dialog).getByText(/said they were available/)).toBeInTheDocument()
    expect(within(dialog).getByLabelText(/^cho/)).not.toBeChecked()
    await user.type(within(dialog).getByLabelText('Where to?'), 'Session 12')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.createGameSession).toHaveBeenCalledWith(
        'c1',
        expect.objectContaining({
          title: 'Session 12',
          status: 'played',
          gm_id: 'olive',
          attended: ['bob'],
        })
      )
    )
  })

  it('leaves alone who was ticked by hand when the date changes', async () => {
    const user = await show('olive')
    await user.click(await screen.findByRole('button', { name: 'Record a session' }))
    const dialog = screen.getByRole('dialog')
    await user.click(within(dialog).getByLabelText(/^cho/))
    api.getAvailabilityOn.mockResolvedValue({
      session_date: '',
      answers: [{ user_id: 'bob', status: 'available' }],
    })
    const date = within(dialog).getByLabelText('Date')
    await user.clear(date)
    await user.type(date, '2026-01-02')
    await waitFor(() => expect(api.getAvailabilityOn).toHaveBeenCalledWith('c1', '2026-01-02'))
    await act(async () => {})
    expect(within(dialog).getByLabelText(/^bob/)).not.toBeChecked()
    expect(within(dialog).getByLabelText(/^cho/)).toBeChecked()
  })

  it('chooses the players out of a long table by searching it', async () => {
    lists([scheduled({ players: [player('bob')] })])
    const crowd = Array.from({ length: 30 }, (_, i) => `extra${i}`)
    const user = await show('olive', { table: campaign(crowd) })
    await menu(user, 'Choose players')
    const dialog = screen.getByRole('dialog', { name: 'Players for The Sunken Keep' })
    await user.click(within(dialog).getByLabelText(/^bob/))
    await user.type(within(dialog).getByRole('textbox'), 'extra17')
    expect(within(dialog).getAllByRole('checkbox')).toHaveLength(1)
    await user.click(within(dialog).getByLabelText('extra17'))
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(api.choosePlayers.mock.calls).toEqual([
      ['c1', 's1', { add: ['extra17'], remove: ['bob'] }],
    ])
  })

  it.each([
    ['Call off', scheduled(), 'cancelled'],
    ['Back to proposals', scheduled(), 'proposed'],
    ['Put it back on', scheduled({ status: 'cancelled' }), 'scheduled'],
    ['Put it back on', session({ status: 'cancelled' }), 'proposed'],
  ])('%s moves it on', async (item, row, status) => {
    lists([row])
    const user = await show('olive')
    await menu(user, item)
    expect(api.updateGameSession).toHaveBeenCalledWith('c1', 's1', { status })
  })

  it('asks before calling off or removing one', async () => {
    vi.mocked(window.confirm).mockReturnValue(false)
    lists([scheduled({ can_edit: true })])
    const user = await show('olive')
    await menu(user, 'Call off')
    await menu(user, 'Remove')
    expect(window.confirm).toHaveBeenCalledTimes(2)
    expect(api.updateGameSession).not.toHaveBeenCalled()
    expect(api.deleteGameSession).not.toHaveBeenCalled()
  })

  it('closes the menu on a click elsewhere', async () => {
    lists([scheduled()])
    const user = await show('olive')
    await user.click(await screen.findByRole('button', { name: /^Actions for/ }))
    expect(screen.getByRole('menu')).toBeInTheDocument()
    await user.click(document.body)
    expect(screen.queryByRole('menu')).toBeNull()
  })
})

describe('the lists', () => {
  it('brings the older ones a page at a time', async () => {
    const past = Array.from({ length: 21 }, (_, i) =>
      scheduled({ id: `s${i}`, title: `Outing ${i}`, status: 'played' })
    )
    api.listGameSessions.mockImplementation(
      (_id: string, state: string, offset: number, limit: number) =>
        Promise.resolve(
          state === 'open'
            ? { sessions: [], total: 0 }
            : { sessions: past.slice(offset, offset + limit), total: 21 }
        )
    )
    const user = await show('bob')
    await user.click(await screen.findByRole('button', { name: 'Past' }))
    await card('Outing 0')
    expect(screen.queryByRole('article', { name: 'Outing 20' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Show older sessions' }))
    await card('Outing 20')
    expect(screen.queryByRole('button', { name: 'Show older sessions' })).toBeNull()
  })

  it('offers to try again when they can’t be loaded', async () => {
    api.listGameSessions.mockRejectedValueOnce(new Error('down'))
    const user = await show('bob')
    await user.click(await screen.findByRole('button', { name: /try again/i }))
    expect(await screen.findByText(/^Nothing planned yet/)).toBeInTheDocument()
  })

  it('shows what somebody else changes', async () => {
    installLive()
    try {
      await show('bob')
      await screen.findByText(/^Nothing planned yet/)
      await sayHello()
      lists([session()])
      tell({ type: 'game_sessions.updated', campaign_id: 'other' })
      tell({ type: 'game_sessions.updated', campaign_id: 'c1' })
      await card()
    } finally {
      uninstallLive()
    }
  })
})
