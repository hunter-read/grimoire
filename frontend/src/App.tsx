import { useLocation } from 'react-router-dom'
import { useAuth } from './context/AuthContext'
import { FavoritesProvider } from './context/FavoritesContext'
import { AudioPlayerProvider } from './context/AudioPlayerContext'
import { SoundboardProvider } from './context/SoundboardContext'
import { ThemeProvider } from './context/ThemeContext'
import SetupView from './views/SetupView'
import LoginView from './views/LoginView'
import LoadingScreen from './components/LoadingScreen'
import AppShell from './components/AppShell'
import ShareView from './views/ShareView'
import AppSignInView from './views/AppSignInView'
import McpConsentView from './views/McpConsentView'
import { tryDecodeURIComponent } from './utils/safeDecode'

export default function App() {
  // App is always rendered inside AuthProvider (see main.tsx).
  const { status, user, login } = useAuth()!
  const { pathname, search } = useLocation()

  // A share link's page is public (issue #541): it renders for anyone, signed
  // in or not, before any of the auth gates below.
  const share = /^\/share\/([^/]+)\/?$/.exec(pathname)
  // A token that won't decode (a mangled `%` escape) names no link, so it gets
  // the same not-found page as an unknown one.
  if (share) return <ShareView token={tryDecodeURIComponent(share[1])} />

  // So is the page that asks before the desktop or mobile app is signed in: the
  // sign-in it finishes is the app's, whoever this browser is signed in as.
  if (/^\/oauth\/app\/?$/.test(pathname)) {
    return <AppSignInView requestId={new URLSearchParams(search).get('request')} />
  }

  if (status === 'loading') return <LoadingScreen />
  if (status === 'uninitialized') return <SetupView onSetup={login} />
  if (status === 'unauthenticated') return <LoginView onLogin={login} />
  // An MCP client's sign-in (issue #906) is answered on a page of its own,
  // without the app shell. Signed out, the login page above shows at this same
  // address, so the request survives signing in.
  if (/^\/oauth\/consent\/?$/.test(pathname)) {
    return (
      <ThemeProvider key={user?.id}>
        <McpConsentView requestId={new URLSearchParams(search).get('request')} />
      </ThemeProvider>
    )
  }
  // Keyed by account: if a different user signs in without a page load, every
  // provider below starts over and reads that user's own stored state.
  return (
    <ThemeProvider key={user?.id}>
      <FavoritesProvider>
        <AudioPlayerProvider>
          <SoundboardProvider>
            <AppShell />
          </SoundboardProvider>
        </AudioPlayerProvider>
      </FavoritesProvider>
    </ThemeProvider>
  )
}
