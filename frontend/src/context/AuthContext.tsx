import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useMemo,
  useRef,
  type ReactNode,
} from 'react'
import {
  auth as authApi,
  getAccessToken,
  refreshAccessToken,
  setAccessToken,
  type Schema,
} from '../api'
import { rememberAuthStatus } from '../hooks/usePasswordRules'
import { clearRecentBooks, setRecentAccount } from '../hooks/useBookPrefs'
import { clearAllDrafts } from '../utils/noteDrafts'
import { forgetSystems } from '../utils/systemsListCache'
import { restartLive } from '../lib/liveEvents'

export type AuthStatus = 'loading' | 'uninitialized' | 'unauthenticated' | 'authenticated'

/** The signed-in user: from /auth/me, or the shorter block a login returns. */
export type AuthUser = (Schema<'AuthMeResponse'> | Schema<'LoginUser'>) & {
  /** On /auth/me only; a login response leaves it out. */
  campaign_access?: boolean
}

export interface AuthContextValue {
  status: AuthStatus
  user: AuthUser | null
  login: (token: string, userData: AuthUser) => void
  logout: () => void
  refreshUser: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

/**
 * Drop what this browser remembers about the account that just signed out, so
 * the next person to sign in here starts clean: the recently-opened list, the
 * Library's list of systems, and the per-tab view state (audio queue, searches,
 * scroll positions...) kept in sessionStorage under the `grimoire:` prefix.
 */
function forgetAccount(): void {
  clearRecentBooks()
  setRecentAccount(null)
  forgetSystems()
  try {
    const keys: string[] = []
    for (let i = 0; i < sessionStorage.length; i++) {
      const k = sessionStorage.key(i)
      if (k?.startsWith('grimoire:')) keys.push(k)
    }
    keys.forEach((k) => sessionStorage.removeItem(k))
  } catch {}
}

const fetchMe = (token: string): Promise<AuthUser | null> =>
  fetch('/api/auth/me', { headers: { Authorization: `Bearer ${token}` } })
    .then((r) => (r.ok ? (r.json() as Promise<AuthUser>) : null))
    .catch(() => null)

export function AuthProvider({ children }: { children?: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [user, setUserState] = useState<AuthUser | null>(null)

  // Every account-scoped store follows the signed-in user. Set before the state
  // update so the views that mount for this user already read their own data.
  const accountRef = useRef<string | undefined>(undefined)
  const setUser = useCallback((next: AuthUser | null) => {
    setRecentAccount(next?.id)
    // Live updates belong to an account too, and outlast the page a moment.
    if (accountRef.current !== next?.id) restartLive()
    accountRef.current = next?.id
    setUserState(next)
  }, [])

  useEffect(() => {
    // Normally null: the token lives in memory only, so a fresh page load
    // resumes the session from the refresh cookie below.
    const token = getAccessToken()

    // Validate the stored token, falling back to a refresh. Access tokens are
    // short-lived (issue #157), so a returning user almost always arrives with
    // an expired one — that must resume the session from the refresh cookie
    // rather than bounce them to the login screen.
    const resolveSession = async (): Promise<AuthUser | null> => {
      if (token) {
        const me = await fetchMe(token)
        if (me) return me
        // The stored token is no good. Drop it now rather than at the end of
        // this chain, so we never leave a rejected token sitting in storage if
        // the refresh below fails or throws.
        setAccessToken(null)
      }

      // Either there was no token or it was rejected. A live refresh cookie
      // still resumes the session; anything else means genuinely logged out.
      const refreshed = await refreshAccessToken()
      if (!refreshed) return null
      return fetchMe(refreshed)
    }

    fetch('/api/auth/status')
      .then((r) => r.json() as Promise<Schema<'AuthStatusResponse'>>)
      .then((authStatus) => {
        // The same response carries the password minimums the forms show.
        rememberAuthStatus(authStatus)
        if (!authStatus.initialized) {
          setStatus('uninitialized')
          return
        }
        return resolveSession().then((userData) => {
          if (userData) {
            setUser(userData)
            setStatus('authenticated')
          } else {
            setAccessToken(null)
            setStatus('unauthenticated')
          }
        })
      })
      .catch(() => setStatus('unauthenticated'))

    const handleUnauthorized = () => {
      setAccessToken(null)
      forgetAccount()
      setUser(null)
      setStatus('unauthenticated')
    }
    window.addEventListener('grimoire:unauthorized', handleUnauthorized)
    return () => window.removeEventListener('grimoire:unauthorized', handleUnauthorized)
  }, [setUser])

  const login = useCallback(
    (token: string, userData: AuthUser) => {
      setAccessToken(token)
      sessionStorage.removeItem('grimoire:suppress_oidc_autolaunch')
      setUser(userData)
      setStatus('authenticated')
    },
    [setUser]
  )

  const logout = useCallback(() => {
    // Clear the server-side session cookie so media/download GETs can no longer
    // authenticate. Best-effort — local state is cleared regardless.
    authApi.logout().catch(() => {})
    setAccessToken(null)
    forgetAccount()
    clearAllDrafts()
    // One-shot: prevents the OIDC auto-launch from immediately redirecting
    // the user back to the IdP after they explicitly logged out.
    sessionStorage.setItem('grimoire:suppress_oidc_autolaunch', '1')
    setUser(null)
    setStatus('unauthenticated')
  }, [setUser])

  const refreshUser = useCallback(async () => {
    // Normally null: the token lives in memory only, so a fresh page load
    // resumes the session from the refresh cookie below.
    const token = getAccessToken()
    if (!token) return
    const userData = await fetch('/api/auth/me', {
      headers: { Authorization: `Bearer ${token}` },
    }).then((r) => (r.ok ? (r.json() as Promise<AuthUser>) : null))
    if (userData) setUser(userData)
  }, [setUser])

  // Memoised, so consumers re-render for a sign-in change and nothing else.
  const value = useMemo<AuthContextValue>(
    () => ({ status, user, login, logout, refreshUser }),
    [status, user, login, logout, refreshUser]
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue | null {
  return useContext(AuthContext)
}
