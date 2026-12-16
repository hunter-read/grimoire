import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import api, { type Schema } from '../../../api'
import { errorMessage } from './oidcSettings'
import { primaryBtnStyle } from './oidcStyles'

interface Props {
  /** keep: record the current issuer on every link; forget: clear links from other issuers. */
  action: 'keep' | 'forget'
}

/** One of the sign-in link actions: a button with its hint, a confirm and the outcome. */
export default function OIDCLinkAction({ action }: Props) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const key = `authSettings.oidc.${action}Links`
  const hintId = `oidc_${action}_links-hint`

  const run = async () => {
    if (busy || !window.confirm(t(`${key}Confirm`))) return
    setBusy(true)
    setStatus('')
    setError('')
    try {
      const { links } = (await api.post(`/auth/openid/${action}-links`)) as Schema<'LinksResponse'>
      setStatus(t(`${key}Done`, { count: links }))
    } catch (e) {
      setError(errorMessage(e) || t(`${key}Failed`))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ marginBottom: 12 }}>
      <button
        type="button"
        onClick={() => void run()}
        aria-describedby={hintId}
        // Not disabled mid-request: that would drop the focus it has.
        aria-disabled={busy || undefined}
        style={{
          ...primaryBtnStyle,
          opacity: busy ? 0.6 : 1,
          cursor: busy ? 'default' : 'pointer',
        }}
      >
        {t(key)}
      </button>
      <div
        id={hintId}
        style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4, lineHeight: 1.5 }}
      >
        {t(`${key}Hint`)}
      </div>
      <div role="status" style={{ fontSize: 12, color: 'var(--text-dim)', marginTop: 4 }}>
        {status}
      </div>
      {error && (
        <div role="alert" style={{ fontSize: 12, color: 'var(--red)', marginTop: 4 }}>
          {error}
        </div>
      )}
    </div>
  )
}
