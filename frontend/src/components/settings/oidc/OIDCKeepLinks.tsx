import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import api, { type Schema } from '../../../api'
import { errorMessage } from './oidcSettings'
import { fieldLabelStyle, primaryBtnStyle } from './oidcStyles'

/**
 * After the provider's issuer changes while it stays the same provider (a new
 * address, say), keep everyone's sign-in link: until then a linked account
 * that matches nothing else is refused at sign-in.
 */
export default function OIDCKeepLinks() {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')

  const keep = async () => {
    if (busy || !window.confirm(t('authSettings.oidc.keepLinksConfirm'))) return
    setBusy(true)
    setStatus('')
    setError('')
    try {
      const { links } = (await api.post('/auth/openid/keep-links')) as Schema<'KeepLinksResponse'>
      setStatus(t('authSettings.oidc.keepLinksDone', { count: links }))
    } catch (e) {
      setError(errorMessage(e) || t('authSettings.oidc.keepLinksFailed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ marginTop: 14 }}>
      <div id="oidc_keep_links-label" style={fieldLabelStyle}>
        {t('authSettings.oidc.keepLinksTitle')}
      </div>
      <div
        id="oidc_keep_links-hint"
        style={{ fontSize: 12, color: 'var(--text-muted)', margin: '0 0 8px', lineHeight: 1.5 }}
      >
        {t('authSettings.oidc.keepLinksHint')}
      </div>
      <button
        type="button"
        onClick={() => void keep()}
        aria-describedby="oidc_keep_links-hint"
        // Not disabled mid-request: that would drop the focus it has.
        aria-disabled={busy || undefined}
        style={{
          ...primaryBtnStyle,
          opacity: busy ? 0.6 : 1,
          cursor: busy ? 'default' : 'pointer',
        }}
      >
        {t('authSettings.oidc.keepLinks')}
      </button>
      <div role="status" style={{ fontSize: 12, color: 'var(--text-dim)', marginTop: 6 }}>
        {status}
      </div>
      {error && (
        <div role="alert" style={{ fontSize: 12, color: 'var(--red)', marginTop: 6 }}>
          {error}
        </div>
      )}
    </div>
  )
}
