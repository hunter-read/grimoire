/**
 * The current access token, held in memory only.
 *
 * The HttpOnly session cookie already carries the same JWT for image and
 * download requests, and the refresh cookie gets a new one after a reload
 * (`AuthContext` does that at start-up), so there is no reason to also leave a
 * copy in `localStorage`, where any script on the page could read it.
 */
let accessToken: string | null = null

// Older builds kept a copy in localStorage. Nothing reads it any more; drop it.
try {
  localStorage.removeItem('grimoire_token')
} catch {
  // Storage can be unavailable (private mode, blocked site data).
}

export function getAccessToken(): string | null {
  return accessToken
}

export function setAccessToken(token: string | null): void {
  accessToken = token
}

/**
 * Whose the current access token is: its `sub`, the user's id. Null without a
 * token, or for one that can't be read.
 */
export function accessTokenUser(): string | null {
  const sub = claims()?.sub
  return sub === undefined || sub === null ? null : String(sub)
}

/**
 * When the current access token expires, in milliseconds since the epoch (its
 * `exp`). Null without a token, or for one that can't be read or has no expiry.
 */
export function accessTokenExpiry(): number | null {
  return claimTime('exp')
}

/**
 * When the current access token was issued, in milliseconds since the epoch (its
 * `iat`). Null without a token, or for one that can't be read or has no `iat`.
 */
export function accessTokenIssuedAt(): number | null {
  return claimTime('iat')
}

// A NumericDate claim (seconds since the epoch) in milliseconds.
function claimTime(name: 'exp' | 'iat'): number | null {
  const value = claims()?.[name]
  return typeof value === 'number' ? value * 1000 : null
}

// The current token's claims, or null without a token or for one that can't be
// read. Decoded only, never verified: checking the signature is the server's job.
function claims(): Record<string, unknown> | null {
  const payload = accessToken?.split('.')[1]
  if (!payload) return null
  try {
    const parsed: unknown = JSON.parse(atob(payload.replace(/-/g, '+').replace(/_/g, '/')))
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null
  } catch {
    return null
  }
}
