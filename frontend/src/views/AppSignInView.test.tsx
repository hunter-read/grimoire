import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import AppSignInView from './AppSignInView'
import { appSignIns } from '../api'
import { sendBrowserTo } from '../utils/sendBrowserTo'

vi.mock('../api', () => ({ appSignIns: { get: vi.fn(), answer: vi.fn() } }))
vi.mock('../utils/sendBrowserTo', () => ({ sendBrowserTo: vi.fn() }))

const httpError = (status: number) => Object.assign(new Error(String(status)), { status })
const button = (name: string) => screen.findByRole('button', { name })

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(appSignIns.get).mockResolvedValue({ username: 'scott', display_name: 'Scott P' })
})

describe('AppSignInView', () => {
  it('names the account and warns about a sign-in nobody asked for', async () => {
    render(<AppSignInView requestId="r1" />)
    expect(
      await screen.findByRole('heading', { name: 'Sign the Grimoire app in as Scott P?' })
    ).toBeInTheDocument()
    expect(screen.getByText('scott')).toBeInTheDocument()
    expect(await button('Sign in')).toHaveAccessibleDescription(/If you didn't, choose Cancel/)
    expect(appSignIns.get).toHaveBeenCalledWith('r1')
    expect(appSignIns.answer).not.toHaveBeenCalled()
  })

  it('uses the username when there is no display name', async () => {
    vi.mocked(appSignIns.get).mockResolvedValue({ username: 'scott', display_name: null })
    render(<AppSignInView requestId="r1" />)
    expect(await screen.findByText('Sign the Grimoire app in as scott?')).toBeInTheDocument()
    expect(screen.queryByText('scott')).toBeNull()
  })

  it.each([
    ['Sign in', true, 'grimoire://oauth?code=c', 'You can go back to the app'],
    ['Cancel', false, 'grimoire://oauth?error=no', 'Sign-in cancelled'],
  ])('%s sends the browser back to the app, once', async (name, allow, address, title) => {
    vi.mocked(appSignIns.answer).mockResolvedValue({ redirect_to: address })
    render(<AppSignInView requestId="r1" />)
    const pressed = await button(name)
    fireEvent.click(pressed)
    fireEvent.click(pressed)
    expect(await screen.findByText(title)).toBeInTheDocument()
    expect(sendBrowserTo).toHaveBeenCalledExactlyOnceWith(address)
    // For a browser that won't open an app by itself.
    expect(screen.getByRole('link', { name: 'Open the app' })).toHaveAttribute('href', address)
    expect(appSignIns.answer).toHaveBeenCalledExactlyOnceWith('r1', allow)
  })

  it('can be tried again when the answer did not get through', async () => {
    vi.mocked(appSignIns.answer).mockRejectedValueOnce(httpError(500))
    vi.mocked(appSignIns.answer).mockResolvedValueOnce({ redirect_to: 'grimoire://oauth?code=c' })
    render(<AppSignInView requestId="r1" />)
    fireEvent.click(await button('Sign in'))
    expect(await screen.findByRole('alert')).toHaveTextContent("That didn't work. Try again.")
    fireEvent.click(await button('Sign in'))
    await waitFor(() => expect(sendBrowserTo).toHaveBeenCalledWith('grimoire://oauth?code=c'))
  })

  it('says so when the request ran out before the answer', async () => {
    vi.mocked(appSignIns.answer).mockRejectedValue(httpError(404))
    render(<AppSignInView requestId="r1" />)
    fireEvent.click(await button('Sign in'))
    expect(await screen.findByText("This sign-in request isn't available")).toBeInTheDocument()
    expect(sendBrowserTo).not.toHaveBeenCalled()
  })

  it.each([
    [404, "This sign-in request isn't available"],
    [500, "Couldn't load this sign-in request"],
  ])('offers no buttons after a %i', async (status, title) => {
    vi.mocked(appSignIns.get).mockRejectedValue(httpError(status))
    render(<AppSignInView requestId="r1" />)
    expect(await screen.findByText(title)).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('asks the server nothing without a request id', () => {
    render(<AppSignInView requestId={null} />)
    expect(screen.getByText("This sign-in request isn't available")).toBeInTheDocument()
    expect(appSignIns.get).not.toHaveBeenCalled()
  })
})
