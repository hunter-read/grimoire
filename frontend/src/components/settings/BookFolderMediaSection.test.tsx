import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import BookFolderMediaSection from './BookFolderMediaSection'
import { settings as settingsApi } from '../../api'
import type { Schema } from '../../api'

type Settings = Schema<'SettingsResponse'>

vi.mock('../../api', () => ({
  settings: { get: vi.fn(), patch: vi.fn() },
}))

function mockSettings(overrides = {}) {
  vi.mocked(settingsApi.get).mockResolvedValue({
    book_folder_media_in_galleries: false,
    book_folder_media_in_galleries_env_locked: false,
    ...overrides,
  } as Settings)
  vi.mocked(settingsApi.patch).mockResolvedValue({} as Settings)
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('BookFolderMediaSection', () => {
  it('loads the current setting and renders unchecked when it is off', async () => {
    mockSettings()
    render(<BookFolderMediaSection />)
    const checkbox = await screen.findByLabelText(
      'Show maps, tokens and audio from book folders in the galleries'
    )
    expect(checkbox).not.toBeChecked()
    expect(checkbox).not.toBeDisabled()
  })

  it('reflects a persisted true value as checked', async () => {
    mockSettings({ book_folder_media_in_galleries: true })
    render(<BookFolderMediaSection />)
    const checkbox = await screen.findByLabelText(
      'Show maps, tokens and audio from book folders in the galleries'
    )
    expect(checkbox).toBeChecked()
  })

  it('toggles the setting and persists the new value', async () => {
    mockSettings()
    render(<BookFolderMediaSection />)
    const checkbox = await screen.findByLabelText(
      'Show maps, tokens and audio from book folders in the galleries'
    )
    fireEvent.click(checkbox)
    await waitFor(() =>
      expect(settingsApi.patch).toHaveBeenCalledWith({
        book_folder_media_in_galleries: true,
      })
    )
  })

  it('reverts the box and shows the error when saving fails', async () => {
    mockSettings()
    vi.mocked(settingsApi.patch).mockRejectedValue(new Error('save failed'))
    render(<BookFolderMediaSection />)
    const checkbox = await screen.findByLabelText(
      'Show maps, tokens and audio from book folders in the galleries'
    )
    fireEvent.click(checkbox)
    expect(await screen.findByRole('alert')).toHaveTextContent('save failed')
    expect(checkbox).not.toBeChecked()
    await waitFor(() => expect(checkbox).not.toBeDisabled())
  })

  it('disables the toggle and shows a notice when env-locked', async () => {
    mockSettings({
      book_folder_media_in_galleries: true,
      book_folder_media_in_galleries_env_locked: true,
    })
    render(<BookFolderMediaSection />)
    const checkbox = await screen.findByLabelText(
      'Show maps, tokens and audio from book folders in the galleries'
    )
    expect(checkbox).toBeDisabled()
    expect(screen.getByText(/BOOK_FOLDER_MEDIA_IN_GALLERIES/)).toBeInTheDocument()
  })

  it('falls back to defaults when the settings request fails', async () => {
    vi.mocked(settingsApi.get).mockRejectedValue(new Error('boom'))
    render(<BookFolderMediaSection />)
    const checkbox = await screen.findByLabelText(
      'Show maps, tokens and audio from book folders in the galleries'
    )
    expect(checkbox).not.toBeChecked()
    expect(checkbox).not.toBeDisabled()
  })
})
