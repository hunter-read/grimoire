import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import OIDCKeepLinks from './OIDCKeepLinks'
import api from '../../../api'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, opts?: { count?: number }) =>
      opts?.count !== undefined ? `${k}:${opts.count}` : k,
  }),
}))

vi.mock('../../../api', () => ({ default: { post: vi.fn() } }))

beforeEach(() => {
  vi.clearAllMocks()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})

const press = () =>
  userEvent.click(screen.getByRole('button', { name: 'authSettings.oidc.keepLinks' }))

describe('OIDCKeepLinks', () => {
  it('keeps the links once confirmed and says how many', async () => {
    vi.mocked(api.post).mockResolvedValue({ links: 3 })
    render(<OIDCKeepLinks />)
    await press()
    expect(window.confirm).toHaveBeenCalledWith('authSettings.oidc.keepLinksConfirm')
    expect(api.post).toHaveBeenCalledWith('/auth/openid/keep-links')
    expect(await screen.findByText('authSettings.oidc.keepLinksDone:3')).toBeInTheDocument()
  })

  it('does nothing when the confirm is cancelled', async () => {
    vi.mocked(window.confirm).mockReturnValue(false)
    render(<OIDCKeepLinks />)
    await press()
    expect(api.post).not.toHaveBeenCalled()
  })

  it("shows the server's message when it fails", async () => {
    vi.mocked(api.post).mockRejectedValue(new Error('Sign-in settings need a signed-in session'))
    render(<OIDCKeepLinks />)
    await press()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Sign-in settings need a signed-in session'
    )
  })

  it('falls back to its own message when the error has none', async () => {
    vi.mocked(api.post).mockRejectedValue({})
    render(<OIDCKeepLinks />)
    await press()
    expect(await screen.findByRole('alert')).toHaveTextContent('authSettings.oidc.keepLinksFailed')
  })

  it('ignores a second press while the first is running', async () => {
    let finish: (v: { links: number }) => void = () => {}
    vi.mocked(api.post).mockReturnValue(new Promise((r) => (finish = r)))
    render(<OIDCKeepLinks />)
    await press()
    await press()
    expect(api.post).toHaveBeenCalledTimes(1)
    finish({ links: 0 })
    expect(await screen.findByText('authSettings.oidc.keepLinksDone:0')).toBeInTheDocument()
  })
})
