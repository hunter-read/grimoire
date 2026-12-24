import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import RescanButton from './RescanButton'

vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}))

let role = 'admin'
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: { role } }) }))

import api from '../api'

beforeEach(() => {
  vi.resetAllMocks()
  role = 'admin'
  vi.mocked(api.get).mockResolvedValue({ running: false, phase: null })
  vi.mocked(api.post).mockResolvedValue({})
})

describe('RescanButton', () => {
  it('opens the modal and posts the scoped rescan on confirm', async () => {
    render(<RescanButton scope="books/D&D 5e/adventure" />)
    fireEvent.click(screen.getByRole('button', { name: /rescan/i }))

    const confirm = await screen.findByText('Start rescan')
    fireEvent.click(confirm)

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/rescan', {
        scope: 'books/D&D 5e/adventure',
        metadata_mode: 'new',
      })
    })
  })

  it.each(['gm', 'player'])('is not offered to a %s, who may not scan', (other) => {
    role = other
    render(<RescanButton scope="books/D&D 5e" />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('says so when the scan cannot be started', async () => {
    vi.mocked(api.post).mockRejectedValue(new Error('A scan is already running'))
    render(<RescanButton scope="books/D&D 5e" />)
    fireEvent.click(screen.getByRole('button', { name: /rescan/i }))
    fireEvent.click(await screen.findByText('Start rescan'))
    expect(await screen.findByRole('alert')).toHaveTextContent('A scan is already running')
  })

  it('posts the selected metadata mode', async () => {
    render(<RescanButton scope="maps/Forests" />)
    fireEvent.click(screen.getByRole('button', { name: /rescan/i }))

    fireEvent.click(await screen.findByText('Update missing metadata'))
    fireEvent.click(screen.getByText('Start rescan'))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/rescan', {
        scope: 'maps/Forests',
        metadata_mode: 'missing',
      })
    })
  })
})
