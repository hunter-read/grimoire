import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import OIDCLinkActions from './OIDCLinkActions'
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

const press = (action: 'keep' | 'forget') =>
  userEvent.click(screen.getByRole('button', { name: `authSettings.oidc.${action}Links` }))

describe('OIDCLinkActions', () => {
  it('explains both actions', () => {
    render(<OIDCLinkActions />)
    expect(screen.getByText('authSettings.oidc.linksHint')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'authSettings.oidc.keepLinks' })
    ).toHaveAccessibleDescription('authSettings.oidc.keepLinksHint')
    expect(
      screen.getByRole('button', { name: 'authSettings.oidc.forgetLinks' })
    ).toHaveAccessibleDescription('authSettings.oidc.forgetLinksHint')
  })

  it.each(['keep', 'forget'] as const)(
    '%s runs once confirmed and says how many',
    async (action) => {
      vi.mocked(api.post).mockResolvedValue({ links: 3 })
      render(<OIDCLinkActions />)
      await press(action)
      expect(window.confirm).toHaveBeenCalledWith(`authSettings.oidc.${action}LinksConfirm`)
      expect(api.post).toHaveBeenCalledWith(`/auth/openid/${action}-links`)
      expect(await screen.findByText(`authSettings.oidc.${action}LinksDone:3`)).toBeInTheDocument()
    }
  )

  it('does nothing when the confirm is cancelled', async () => {
    vi.mocked(window.confirm).mockReturnValue(false)
    render(<OIDCLinkActions />)
    await press('forget')
    expect(api.post).not.toHaveBeenCalled()
  })

  it("shows the server's message when it fails", async () => {
    vi.mocked(api.post).mockRejectedValue(new Error("Could not find the provider's issuer."))
    render(<OIDCLinkActions />)
    await press('keep')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Could not find the provider's issuer."
    )
  })

  it('falls back to its own message when the error has none', async () => {
    vi.mocked(api.post).mockRejectedValue({})
    render(<OIDCLinkActions />)
    await press('forget')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'authSettings.oidc.forgetLinksFailed'
    )
  })

  it('ignores a second press while the first is running', async () => {
    let finish: (v: { links: number }) => void = () => {}
    vi.mocked(api.post).mockReturnValue(new Promise((r) => (finish = r)))
    render(<OIDCLinkActions />)
    await press('keep')
    await press('keep')
    expect(api.post).toHaveBeenCalledTimes(1)
    finish({ links: 0 })
    expect(await screen.findByText('authSettings.oidc.keepLinksDone:0')).toBeInTheDocument()
  })
})
