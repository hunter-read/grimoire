import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

describe('accessToken', () => {
  beforeEach(() => {
    vi.resetModules()
  })

  it('drops a copy an older build left in localStorage', async () => {
    localStorage.setItem('grimoire_token', 'left-over')
    await import('./accessToken')
    expect(localStorage.getItem('grimoire_token')).toBeNull()
  })

  it('holds the token in memory only', async () => {
    const { getAccessToken, setAccessToken } = await import('./accessToken')
    expect(getAccessToken()).toBeNull()
    setAccessToken('abc')
    expect(getAccessToken()).toBe('abc')
    expect(localStorage.getItem('grimoire_token')).toBeNull()
    setAccessToken(null)
    expect(getAccessToken()).toBeNull()
  })
})

describe('accessTokenUser', () => {
  it("reads whose the token is from its 'sub'", async () => {
    const { accessTokenUser, setAccessToken } = await import('./accessToken')
    const part = (claims: object) => btoa(JSON.stringify(claims)).replace(/=+$/, '')
    expect(accessTokenUser()).toBeNull()
    setAccessToken(`h.${part({ sub: '7', role: 'gm' })}.s`)
    expect(accessTokenUser()).toBe('7')
    setAccessToken(`h.${part({ role: 'gm' })}.s`)
    expect(accessTokenUser()).toBeNull()
    setAccessToken('not-a-jwt')
    expect(accessTokenUser()).toBeNull()
    setAccessToken('h.%%%.s')
    expect(accessTokenUser()).toBeNull()
    setAccessToken(null)
  })
})

describe('accessTokenExpiry', () => {
  it("reads when the token expires from its 'exp'", async () => {
    const { accessTokenExpiry, setAccessToken } = await import('./accessToken')
    const part = (claims: unknown) => btoa(JSON.stringify(claims)).replace(/=+$/, '')
    expect(accessTokenExpiry()).toBeNull()
    setAccessToken(`h.${part({ sub: '7', exp: 1700000000 })}.s`)
    expect(accessTokenExpiry()).toBe(1700000000 * 1000)
    // No expiry claim, or one that is not a number.
    setAccessToken(`h.${part({ sub: '7' })}.s`)
    expect(accessTokenExpiry()).toBeNull()
    setAccessToken(`h.${part({ exp: 'soon' })}.s`)
    expect(accessTokenExpiry()).toBeNull()
    // A payload that is valid JSON but not an object.
    setAccessToken(`h.${part(42)}.s`)
    expect(accessTokenExpiry()).toBeNull()
    setAccessToken('not-a-jwt')
    expect(accessTokenExpiry()).toBeNull()
    setAccessToken(null)
  })
})

describe('accessTokenIssuedAt', () => {
  it("reads when the token was issued from its 'iat'", async () => {
    const { accessTokenIssuedAt, setAccessToken } = await import('./accessToken')
    const part = (claims: unknown) => btoa(JSON.stringify(claims)).replace(/=+$/, '')
    expect(accessTokenIssuedAt()).toBeNull()
    setAccessToken(`h.${part({ iat: 1700000000, exp: 1700001800 })}.s`)
    expect(accessTokenIssuedAt()).toBe(1700000000 * 1000)
    setAccessToken(`h.${part({ exp: 1700001800 })}.s`)
    expect(accessTokenIssuedAt()).toBeNull()
    setAccessToken(null)
  })
})

describe('refreshAccessToken across tabs', () => {
  const originalLocks = Object.getOwnPropertyDescriptor(navigator, 'locks')

  afterEach(() => {
    if (originalLocks) Object.defineProperty(navigator, 'locks', originalLocks)
    else delete (navigator as { locks?: unknown }).locks
    vi.restoreAllMocks()
  })

  it('runs the refresh inside a Web Lock when the browser has them', async () => {
    vi.resetModules()
    const request = vi.fn((_name: string, fn: () => Promise<unknown>) => fn())
    Object.defineProperty(navigator, 'locks', { value: { request }, configurable: true })
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ token: 'fresh' }),
    }) as unknown as typeof fetch
    const { refreshAccessToken } = await import('./client')
    const { getAccessToken } = await import('./accessToken')
    await expect(refreshAccessToken()).resolves.toBe('fresh')
    expect(request).toHaveBeenCalledWith('grimoire-token-refresh', expect.any(Function))
    expect(getAccessToken()).toBe('fresh')
  })
})
