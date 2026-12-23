import { describe, it, expect, vi, beforeEach } from 'vitest'
import { setAccessToken } from './accessToken'
import { campaigns } from '../api'

type FetchInit = { method?: string; body?: unknown }

const sent = () => {
  const [url, init] = vi.mocked(fetch).mock.calls.at(-1) as unknown as [string, FetchInit]
  return [url, init.method, JSON.parse(String(init.body))]
}

beforeEach(() => {
  localStorage.clear()
  setAccessToken(null)
  vi.restoreAllMocks()
  globalThis.fetch = vi.fn().mockResolvedValue({
    status: 200,
    ok: true,
    headers: { get: () => null },
    text: () => Promise.resolve('{}'),
    json: () => Promise.resolve({}),
  })
})

describe('campaigns: who runs one', () => {
  it('invites as a player unless told otherwise', async () => {
    await campaigns.invite('c1', 'u2')
    expect(sent()).toEqual(['/api/campaigns/c1/invite', 'POST', { user_id: 'u2', role: 'player' }])
    await campaigns.invite('c1', 'u2', 'gm')
    expect(sent()[2]).toEqual({ user_id: 'u2', role: 'gm' })
  })

  it('changes a member’s role, and hands a campaign over', async () => {
    await campaigns.setMemberRole('c1', 'u2', 'gm')
    expect(sent()).toEqual(['/api/campaigns/c1/members/u2/role', 'PUT', { role: 'gm' }])
    await campaigns.transfer('c1', 'u2')
    expect(sent()).toEqual(['/api/campaigns/c1/transfer', 'POST', { user_id: 'u2' }])
  })
})
