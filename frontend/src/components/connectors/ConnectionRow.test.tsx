import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConnectorConnection, ConnectorInfo } from '../../api/connectors'
import ConnectionRow from './ConnectionRow'

const api = vi.hoisted(() => ({
  updateConnection: vi.fn(),
  removeConnection: vi.fn(),
  testConnection: vi.fn(),
}))
vi.mock('../../api/connectors', () => ({ connectors: api }))

const CONNECTOR = {
  id: 'cozy',
  name: 'CozyVTT',
  fixed_address: false,
  key_label: 'API key',
  connections: [],
} as unknown as ConnectorInfo

const OWN: ConnectorConnection = {
  id: 'c-own',
  label: 'Friday group',
  address: 'https://friday.example.org',
  open_address: 'https://friday.example.org',
  uses_instance: false,
  key_hint: 'wxyz',
  account: 'mira',
  checked_at: null,
  updated_at: null,
  problem: null,
  key_help_url: 'https://friday.example.org/profile',
}

function renderRow(connection: ConnectorConnection = OWN) {
  const onChanged = vi.fn(() => Promise.resolve())
  render(<ConnectionRow connector={CONNECTOR} connection={connection} onChanged={onChanged} />)
  return onChanged
}

beforeEach(() => {
  vi.clearAllMocks()
  api.updateConnection.mockResolvedValue({})
  api.removeConnection.mockResolvedValue(undefined)
  api.testConnection.mockResolvedValue({})
})

describe('ConnectionRow', () => {
  it('tests a key', async () => {
    const onChanged = renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'Test' }))
    await waitFor(() => expect(api.testConnection).toHaveBeenCalledWith('cozy', 'c-own'))
    expect(await screen.findByText('CozyVTT accepted the key.')).toBeInTheDocument()
    expect(onChanged).toHaveBeenCalled()
  })

  it('replaces a key', async () => {
    renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'Replace key' }))
    const save = screen.getByRole('button', { name: 'Check and save' })
    expect(save).toBeDisabled()
    expect(screen.getByRole('link', { name: 'Make a key in CozyVTT' })).toHaveAttribute(
      'href',
      'https://friday.example.org/profile'
    )
    await userEvent.type(screen.getByLabelText('New API key'), 'cozy_new')
    await userEvent.click(save)
    await waitFor(() =>
      expect(api.updateConnection).toHaveBeenCalledWith('cozy', 'c-own', { key: 'cozy_new' })
    )
    expect(await screen.findByText('Connected to CozyVTT.')).toBeInTheDocument()
    expect(screen.queryByLabelText('New API key')).toBeNull()
  })

  it('renames one of your own', async () => {
    renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'Rename' }))
    const field = screen.getByLabelText('Name')
    expect(field).toHaveValue('Friday group')
    await userEvent.clear(field)
    await userEvent.type(field, 'Sunday')
    await userEvent.click(screen.getByRole('button', { name: 'Save name' }))
    await waitFor(() =>
      expect(api.updateConnection).toHaveBeenCalledWith('cozy', 'c-own', { label: 'Sunday' })
    )
    expect(await screen.findByText('Name saved.')).toBeInTheDocument()
  })

  it('cancels an edit', async () => {
    renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'Replace key' }))
    await userEvent.type(screen.getByLabelText('New API key'), 'half')
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByLabelText('New API key')).toBeNull()
    expect(api.updateConnection).not.toHaveBeenCalled()
  })

  it('removes a key', async () => {
    renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(api.removeConnection).toHaveBeenCalledWith('cozy', 'c-own'))
  })

  it('shows what went wrong', async () => {
    api.testConnection.mockRejectedValue(new Error('CozyVTT refused the key.'))
    renderRow()
    await userEvent.click(screen.getByRole('button', { name: 'Test' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('CozyVTT refused the key.')
  })

  it('says what is wrong with a saved key', () => {
    renderRow({ ...OWN, problem: 'key_unreadable', key_hint: '' })
    expect(screen.getByText(/can no longer be read/)).toBeInTheDocument()
    expect(screen.getByText('Key saved')).toBeInTheDocument()
  })

  it("names neither the server's own nor offers to rename it", () => {
    renderRow({ ...OWN, uses_instance: true, label: '' })
    expect(screen.queryByText('Friday group')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Rename' })).toBeNull()
  })
})
