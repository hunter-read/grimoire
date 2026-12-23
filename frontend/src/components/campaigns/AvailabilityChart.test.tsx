import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import AvailabilityChart from './AvailabilityChart'

const availability = {
  next_sessions: ['2026-07-01'],
  cancelled_dates: [],
  rows: [
    {
      user_id: 'gm1',
      username: 'Gandalf',
      is_owner: true,
      is_gm: true,
      dates: { '2026-07-01': { status: 'available', is_cancelled: false } },
    },
    {
      user_id: 'player1',
      username: 'Frodo',
      is_owner: false,
      is_gm: false,
      dates: { '2026-07-01': { status: null, is_cancelled: false } },
    },
  ],
}

// Open a row's editable cell menu and pick a status. The chart renders one
// status-picker button per editable cell, in row order.
function pickStatusForCell(cellIndex: number, label: string) {
  const buttons = screen.getAllByTitle((_, el) =>
    ['Available', 'Set availability'].includes(el?.getAttribute('title') ?? '')
  )
  fireEvent.click(buttons[cellIndex])
  // The status options are the cell menu's radio items; the legend renders the
  // same labels as <span>, so scope to the picker menu by role.
  fireEvent.click(screen.getByRole('menuitemradio', { name: label }))
}

describe('AvailabilityChart', () => {
  it("threads the player's user_id when the GM edits a player row", () => {
    const onSetAvailability = vi.fn()
    render(
      <AvailabilityChart
        availability={availability}
        userId="gm1"
        isOwner={true}
        onSetAvailability={onSetAvailability}
        onCancelDate={vi.fn()}
      />
    )

    // Cell index 1 is the player's row (index 0 is the GM's own row).
    pickStatusForCell(1, 'Unavailable')

    expect(onSetAvailability).toHaveBeenCalledWith('2026-07-01', 'unavailable', 'player1')
  })

  it("passes the GM's own user_id when the GM edits their own row", () => {
    const onSetAvailability = vi.fn()
    render(
      <AvailabilityChart
        availability={availability}
        userId="gm1"
        isOwner={true}
        onSetAvailability={onSetAvailability}
        onCancelDate={vi.fn()}
      />
    )

    pickStatusForCell(0, 'Tentative')

    expect(onSetAvailability).toHaveBeenCalledWith('2026-07-01', 'tentative', 'gm1')
  })

  it('renders a player as a read-only icon/dash for a non-owner viewer', () => {
    const onSetAvailability = vi.fn()
    render(
      <AvailabilityChart
        availability={availability}
        userId="player1"
        isOwner={false}
        onSetAvailability={onSetAvailability}
        onCancelDate={vi.fn()}
      />
    )

    // A non-owner sees their own row editable and other rows read-only. The
    // GM row (status 'available') renders as a status icon, not a button.
    const gmRow = screen.getByText('Gandalf').closest('tr')!
    expect(within(gmRow).queryByRole('button')).toBeNull()

    // The "(you)" badge shows on the viewer's own non-owner row.
    expect(screen.getByText('(you)')).toBeTruthy()
  })

  it('shows an em-dash for a read-only cell with no status', () => {
    const noStatus = {
      next_sessions: ['2026-07-01'],
      cancelled_dates: [],
      rows: [
        {
          user_id: 'gm1',
          username: 'Gandalf',
          is_owner: true,
          is_gm: true,
          dates: { '2026-07-01': { status: null, is_cancelled: false } },
        },
        {
          user_id: 'player1',
          username: 'Frodo',
          is_owner: false,
          is_gm: false,
          dates: { '2026-07-01': { status: null, is_cancelled: false } },
        },
      ],
    }
    // Viewer is the player; the GM's row is read-only with no status → em-dash.
    const { container } = render(
      <AvailabilityChart
        availability={noStatus}
        userId="player1"
        isOwner={false}
        onSetAvailability={vi.fn()}
        onCancelDate={vi.fn()}
      />
    )
    expect(container.textContent).toContain('—')
  })

  it('shows the uncancel control on a cancelled date for the GM', () => {
    const onCancelDate = vi.fn()
    const cancelled = {
      next_sessions: ['2026-07-01'],
      cancelled_dates: ['2026-07-01'],
      rows: [
        {
          user_id: 'gm1',
          username: 'Gandalf',
          is_owner: true,
          is_gm: true,
          dates: { '2026-07-01': { status: 'available', is_cancelled: true } },
        },
      ],
    }
    render(
      <AvailabilityChart
        availability={cancelled}
        userId="gm1"
        isOwner={true}
        onSetAvailability={vi.fn()}
        onCancelDate={onCancelDate}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /: Un-cancel session$/ }))
    expect(onCancelDate).toHaveBeenCalledWith('2026-07-01')
  })

  it('returns null when there are no upcoming sessions', () => {
    const { container } = render(
      <AvailabilityChart
        availability={{ next_sessions: [], cancelled_dates: [], rows: [] }}
        userId="gm1"
        isOwner={true}
        onSetAvailability={vi.fn()}
        onCancelDate={vi.fn()}
      />
    )
    expect(container.firstChild).toBeNull()
  })
})

describe('AvailabilityChart for screen readers', () => {
  const renderChart = (props = {}) =>
    render(
      <AvailabilityChart
        availability={availability}
        userId="player1"
        isOwner={false}
        onSetAvailability={vi.fn()}
        onCancelDate={vi.fn()}
        {...props}
      />
    )

  it('is a captioned table with a header per player and per date', () => {
    renderChart()
    const table = screen.getByRole('table', { name: /availability/i })
    expect(within(table).getByRole('rowheader', { name: /Frodo/ })).toBeInTheDocument()
    expect(within(table).getAllByRole('columnheader')).toHaveLength(2)
  })

  it('names each editable cell for its player and session', () => {
    renderChart()
    // Frodo has not answered yet; the cell says whose it is and that.
    const cell = screen.getByRole('button', { name: /^Frodo, .*: No answer yet$/ })
    expect(cell).toHaveAttribute('aria-haspopup', 'menu')
    fireEvent.click(cell)
    expect(cell).toHaveAttribute('aria-expanded', 'true')
    const menu = screen.getByRole('menu', { name: /^Frodo, / })
    expect(within(menu).getAllByRole('menuitemradio')).toHaveLength(3)
  })

  it("says a read-only cell's status in words", () => {
    renderChart()
    // Gandalf's cell is not Frodo's to edit, so it is just the status icon.
    const gandalf = screen.getByRole('rowheader', { name: /Gandalf/ }).closest('tr')!
    expect(within(gandalf).getByText('Available')).toHaveClass('sr-only')
  })
})

describe('AvailabilityChart for a large table', () => {
  const person = (user_id: string, username: string, is_gm = false) => ({
    user_id,
    username,
    is_gm,
    is_owner: user_id === 'gm1',
    dates: { '2026-07-01': { status: null, is_cancelled: false } },
  })
  const large = {
    ...availability,
    rows: [
      person('gm1', 'Gandalf', true),
      ...Array.from({ length: 30 }, (_, i) => person(`p${i}`, `Player ${i}`)),
      person('gm2', 'Saruman', true),
    ],
  }
  const renderLarge = () =>
    render(
      <AvailabilityChart
        availability={large}
        userId="p20"
        isOwner={false}
        onSetAvailability={vi.fn()}
        onCancelDate={vi.fn()}
      />
    )
  const names = () => screen.getAllByRole('rowheader').map((h) => h.textContent)

  it('puts every GM first, then the viewer, then the rest as they came', () => {
    renderLarge()
    expect(names().slice(0, 4)).toEqual(['GandalfGM', 'SarumanGM', 'Player 20(you)', 'Player 0'])
    expect(names()).toHaveLength(32)
  })

  it('finds one person among them', () => {
    renderLarge()
    fireEvent.change(screen.getByRole('textbox', { name: 'Search people…' }), {
      target: { value: 'player 7' },
    })
    expect(names()).toEqual(['Player 7'])
  })
})
