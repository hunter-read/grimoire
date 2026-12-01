import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import DeleteSystemButton from './DeleteSystemButton'
import api from '../../api'

vi.mock('../../api', () => ({
  default: { delete: vi.fn() },
}))

// The transport is mocked above; its generic signatures don't fit a mock's.
const mockDelete = (api as unknown as { delete: Mock }).delete

beforeEach(() => {
  vi.clearAllMocks()
})

const renderButton = () => {
  const onDeleted = vi.fn()
  render(<DeleteSystemButton systemId="sys1" name="Old Line" onDeleted={onDeleted} />)
  return onDeleted
}

describe('DeleteSystemButton', () => {
  it('deletes the system once confirmed', async () => {
    mockDelete.mockResolvedValue({ status: 'deleted' })
    const onDeleted = renderButton()

    await userEvent.click(screen.getByRole('button', { name: /delete system/i }))
    const dialog = screen.getByRole('dialog', { name: /delete old line\?/i })
    expect(dialog).toHaveTextContent(/next scan adds it back/i)
    await userEvent.click(within(dialog).getByRole('button', { name: /delete system/i }))

    await waitFor(() => expect(onDeleted).toHaveBeenCalled())
    expect(mockDelete).toHaveBeenCalledWith('/systems/sys1')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('does nothing when cancelled', async () => {
    const onDeleted = renderButton()

    await userEvent.click(screen.getByRole('button', { name: /delete system/i }))
    await userEvent.click(screen.getByRole('button', { name: /cancel/i }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(mockDelete).not.toHaveBeenCalled()
    expect(onDeleted).not.toHaveBeenCalled()
  })

  it("shows the server's reason when the delete is refused", async () => {
    mockDelete.mockRejectedValue(new Error("1 campaign(s) are played in 'Old Line'."))
    const onDeleted = renderButton()

    await userEvent.click(screen.getByRole('button', { name: /delete system/i }))
    const dialog = screen.getByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: /delete system/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/campaign\(s\) are played in/)
    expect(onDeleted).not.toHaveBeenCalled()
  })
})
