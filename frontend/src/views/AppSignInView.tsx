import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuCheck, LuMonitorSmartphone, LuTriangleAlert, LuX } from 'react-icons/lu'
import { appSignIns, type ApiError, type Schema } from '../api'
import Spinner from '../components/Spinner'
import { PAGE_SPINNER_SIZE } from '../components/spinnerVariants'
import ConsentNotice from '../components/ConsentNotice'
import ConsentPage from '../components/ConsentPage'
import { consentButtonStyle } from '../components/consentStyles'
import { sendBrowserTo } from '../utils/sendBrowserTo'

export interface AppSignInViewProps {
  /** The `request` parameter from the URL; null when there is none. */
  requestId: string | null
}

/**
 * "Sign the app in as you?": `/oauth/app`, where a sign-in the desktop or
 * mobile app started ends up once the provider has said who it is.
 *
 * Any program on the device can start one, and a provider that remembers the
 * browser answers without asking, so this page is where a person gets to say
 * no. It is public: the browser has no Grimoire session here (and may have
 * someone else's), and a cookie from the sign-in says it may answer.
 */
export default function AppSignInView({ requestId }: AppSignInViewProps) {
  const { t } = useTranslation()
  const [account, setAccount] = useState<Schema<'AppSignInRequestOut'> | null>(null)
  const [status, setStatus] = useState<
    'loading' | 'ready' | 'gone' | 'failed' | 'allowed' | 'cancelled'
  >(requestId ? 'loading' : 'gone')
  const [busy, setBusy] = useState<'allow' | 'cancel' | null>(null)
  const [failed, setFailed] = useState(false)
  const [appAddress, setAppAddress] = useState('')
  // A second click can land before the disabled buttons render; this stops it
  // sending a second answer.
  const answered = useRef(false)

  useEffect(() => {
    document.title = 'Grimoire'
    if (!requestId) return
    appSignIns
      .get(requestId)
      .then((data) => {
        setAccount(data)
        setStatus('ready')
      })
      .catch((err: ApiError) => setStatus(err.status === 404 ? 'gone' : 'failed'))
  }, [requestId])

  const answer = async (allow: boolean) => {
    if (!requestId || answered.current) return
    answered.current = true
    setBusy(allow ? 'allow' : 'cancel')
    setFailed(false)
    try {
      const { redirect_to } = await appSignIns.answer(requestId, allow)
      sendBrowserTo(redirect_to)
      // The app's own address opens the app and leaves the browser here. A
      // browser may also refuse to open an app by itself, once the click is
      // some seconds old: the link on the last screen still does.
      setAppAddress(redirect_to)
      setStatus(allow ? 'allowed' : 'cancelled')
    } catch (err) {
      answered.current = false
      setBusy(null)
      if ((err as ApiError).status === 404) setStatus('gone')
      else setFailed(true)
    }
  }

  let body
  if (status === 'loading') {
    body = (
      <div style={{ textAlign: 'center', padding: 24 }}>
        <Spinner size={PAGE_SPINNER_SIZE} />
      </div>
    )
  } else if (status === 'allowed' || status === 'cancelled') {
    body = (
      <>
        <ConsentNotice
          icon={
            status === 'allowed' ? (
              <LuCheck size={32} style={{ color: 'var(--gold)' }} aria-hidden="true" />
            ) : (
              <LuX size={32} style={{ color: 'var(--text-muted)' }} aria-hidden="true" />
            )
          }
          title={
            status === 'allowed' ? t('appSignIn.answeredTitle') : t('appSignIn.cancelledTitle')
          }
        >
          {status === 'allowed' ? t('appSignIn.answeredBody') : t('appSignIn.cancelledBody')}
        </ConsentNotice>
        <div style={{ textAlign: 'center', marginTop: 16 }}>
          <a href={appAddress} style={{ fontSize: 14, color: 'var(--gold)' }}>
            {t('appSignIn.openApp')}
          </a>
        </div>
      </>
    )
  } else if (status !== 'ready' || !account) {
    body = (
      <ConsentNotice
        icon={
          <LuTriangleAlert size={32} style={{ color: 'var(--text-muted)' }} aria-hidden="true" />
        }
        title={status === 'failed' ? t('mcpConsent.failedTitle') : t('mcpConsent.goneTitle')}
      >
        {status === 'failed' ? t('mcpConsent.failedBody') : t('mcpConsent.goneBody')}
      </ConsentNotice>
    )
  } else {
    const name = account.display_name || account.username
    body = (
      <>
        <div style={{ textAlign: 'center', marginBottom: 16 }}>
          <LuMonitorSmartphone size={30} style={{ color: 'var(--gold)' }} aria-hidden="true" />
          <h1 style={{ fontSize: 20, margin: '10px 0 6px', overflowWrap: 'anywhere' }}>
            {t('appSignIn.title', { name })}
          </h1>
          {name !== account.username && (
            <p
              style={{
                fontSize: 13,
                color: 'var(--text-dim)',
                margin: 0,
                overflowWrap: 'anywhere',
              }}
            >
              {account.username}
            </p>
          )}
        </div>
        <p style={{ fontSize: 14, margin: '0 0 10px', lineHeight: 1.6 }}>{t('appSignIn.access')}</p>
        <p
          id="app-sign-in-warning"
          style={{ fontSize: 14, color: 'var(--text-dim)', margin: '0 0 16px', lineHeight: 1.6 }}
        >
          {t('appSignIn.warning')}
        </p>
        {failed && (
          <div role="alert" style={{ fontSize: 13, color: 'var(--danger)', marginBottom: 12 }}>
            {t('mcpConsent.answerFailed')}
          </div>
        )}
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button
            type="button"
            onClick={() => void answer(false)}
            disabled={busy !== null}
            style={consentButtonStyle(false, busy !== null)}
          >
            {busy === 'cancel' && <Spinner size={12} />}
            {t('common.cancel')}
          </button>
          <button
            type="button"
            onClick={() => void answer(true)}
            disabled={busy !== null}
            aria-describedby="app-sign-in-warning"
            style={consentButtonStyle(true, busy !== null)}
          >
            {busy === 'allow' && <Spinner size={12} />}
            {t('appSignIn.allow')}
          </button>
        </div>
      </>
    )
  }

  return <ConsentPage>{body}</ConsentPage>
}
