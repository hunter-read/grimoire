import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import GuestPanel from './GuestPanel'

vi.mock('../../api', () => ({
  campaigns: {
    listGuests: vi.fn(),
    createGuest: vi.fn(),
    regenerateGuestCode: vi.fn(),
    removeGuest: vi.fn(),
    guestShareTemplate: vi.fn(),
  },
}))

import { campaigns } from '../../api'

// The api module is mocked above; reach its helpers as plain vi.fn()s.
const campaignsMock = campaigns as unknown as Record<keyof typeof campaigns, Mock>

beforeEach(() => {
  vi.clearAllMocks()
})

describe('GuestPanel', () => {
  it('lists existing guests with their codes', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    expect(await screen.findByText('Alice')).toBeTruthy()
    expect(screen.getByText('ABC1234567')).toBeTruthy()
  })

  it('finds a guest by name or code once there are many', async () => {
    campaignsMock.listGuests.mockResolvedValue(
      Array.from({ length: 20 }, (_, i) => ({
        id: `m${i}`,
        user_id: `g${i}`,
        nickname: `Guest ${i}`,
        guest_code: `CODE${100 + i}`,
      }))
    )
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    const search = await screen.findByRole('textbox', { name: 'Search people…' })
    fireEvent.change(search, { target: { value: 'code113' } })
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
    expect(screen.getByText('Guest 13')).toBeInTheDocument()
  })

  it('creates a guest and reloads', async () => {
    campaignsMock.listGuests.mockResolvedValue([])
    campaignsMock.createGuest.mockResolvedValue({
      id: 'm2',
      user_id: 'g2',
      nickname: 'Bob',
      guest_code: 'XYZ7654321',
    })
    const onChanged = vi.fn()
    render(<GuestPanel campaignId="c1" onChanged={onChanged} />)
    await screen.findByText(/no guests/i)

    const input = screen.getByPlaceholderText(/nickname/i)
    fireEvent.change(input, { target: { value: 'Bob' } })
    // After create, listGuests is called again — return the new guest.
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm2', user_id: 'g2', nickname: 'Bob', guest_code: 'XYZ7654321' },
    ])
    fireEvent.click(screen.getByText(/^Add$/))

    await waitFor(() => expect(campaigns.createGuest).toHaveBeenCalledWith('c1', 'Bob'))
    expect(onChanged).toHaveBeenCalled()
  })

  it('keeps existing guests but offers no new one when it cannot add', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.regenerateGuestCode.mockResolvedValue({})
    render(<GuestPanel campaignId="c1" canAdd={false} onChanged={vi.fn()} />)
    expect(await screen.findByText('Alice')).toBeTruthy()
    expect(screen.queryByPlaceholderText(/nickname/i)).toBeNull()
    expect(screen.queryByText(/^Add$/)).toBeNull()
    fireEvent.click(screen.getByTitle(/regenerate/i))
    await waitFor(() => expect(campaigns.regenerateGuestCode).toHaveBeenCalledWith('c1', 'm1'))
  })

  it('opens the share modal with copy/email actions', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.guestShareTemplate.mockResolvedValue({
      message: 'join here',
      discord_message: 'discord join',
      mailto_url: 'mailto:test@example.com',
    })
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')

    fireEvent.click(screen.getByTitle(/share/i))

    // ShareBtn buttons + mailto span render inside the modal.
    expect(await screen.findByDisplayValue('join here')).toBeTruthy()
    expect(screen.getByText(/copy for discord/i)).toBeTruthy()
    expect(screen.getByText(/email/i)).toBeTruthy()
  })

  it('copies the share message to the clipboard', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      writable: true,
      configurable: true,
    })
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.guestShareTemplate.mockResolvedValue({
      message: 'join here',
      discord_message: 'discord join',
      mailto_url: 'mailto:test@example.com',
    })
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')
    fireEvent.click(screen.getByTitle(/share/i))
    await screen.findByDisplayValue('join here')

    fireEvent.click(screen.getByText(/copy for discord/i))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('discord join'))
  })

  it('regenerates a guest code', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.regenerateGuestCode.mockResolvedValue({})
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')

    fireEvent.click(screen.getByTitle(/regenerate/i))
    await waitFor(() => expect(campaigns.regenerateGuestCode).toHaveBeenCalledWith('c1', 'm1'))
  })

  it('removes a guest after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.removeGuest.mockResolvedValue({})
    const onChanged = vi.fn()
    render(<GuestPanel campaignId="c1" onChanged={onChanged} />)
    await screen.findByText('Alice')

    fireEvent.click(screen.getByTitle(/remove/i))
    await waitFor(() => expect(campaigns.removeGuest).toHaveBeenCalledWith('c1', 'm1'))
    expect(onChanged).toHaveBeenCalled()
  })

  it('does not remove a guest when confirmation is declined', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')

    fireEvent.click(screen.getByTitle(/remove/i))
    expect(campaigns.removeGuest).not.toHaveBeenCalled()
  })

  it('surfaces an error when regenerate fails', async () => {
    vi.spyOn(window, 'alert').mockImplementation(() => {})
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.regenerateGuestCode.mockRejectedValue(new Error('boom'))
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')

    fireEvent.click(screen.getByTitle(/regenerate/i))
    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('boom'))
  })

  it('closes the share modal', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.guestShareTemplate.mockResolvedValue({
      message: 'join here',
      discord_message: 'discord join',
      mailto_url: 'mailto:test@example.com',
    })
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')
    fireEvent.click(screen.getByTitle(/share/i))
    await screen.findByDisplayValue('join here')

    fireEvent.click(screen.getByText(/close/i))
    await waitFor(() => expect(screen.queryByDisplayValue('join here')).toBeNull())
  })

  it('names each guest action after its guest', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')
    expect(screen.getByRole('button', { name: 'Share the invite for Alice' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Make a new code for Alice' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove guest Alice' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /nickname/i })).toBeInTheDocument()
  })

  it('opens the share message as a dialog that takes focus and closes on Escape', async () => {
    campaignsMock.listGuests.mockResolvedValue([
      { id: 'm1', user_id: 'g1', nickname: 'Alice', guest_code: 'ABC1234567' },
    ])
    campaignsMock.guestShareTemplate.mockResolvedValue({
      message: 'join here',
      discord_message: 'discord join',
      mailto_url: 'mailto:test@example.com',
    })
    render(<GuestPanel campaignId="c1" onChanged={vi.fn()} />)
    await screen.findByText('Alice')
    const share = screen.getByRole('button', { name: 'Share the invite for Alice' })
    share.focus()
    fireEvent.click(share)
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    // The dialog opens after the template request resolves, outside act, so
    // its focus effect can run a tick after it appears: wait for the focus.
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true))
    fireEvent.keyDown(dialog, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(share).toHaveFocus()
  })
})
