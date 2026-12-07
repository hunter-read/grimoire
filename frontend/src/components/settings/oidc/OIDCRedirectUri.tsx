import { useTranslation } from 'react-i18next'
import { LuCircleCheck, LuCopy } from 'react-icons/lu'
import type { OIDCForm } from './useOIDCSettings'

interface OIDCRedirectUriProps {
  form: OIDCForm
}

/** The redirect URI to register with the provider, with a copy button. */
export default function OIDCRedirectUri({ form }: OIDCRedirectUriProps) {
  const { t } = useTranslation()
  const { data, redirectCopied, handleCopyRedirect } = form
  return (
    <div
      style={{
        background: 'var(--bg-card)',
        border: '1px solid var(--border)',
        borderRadius: 8,
        padding: 12,
        marginBottom: 20,
      }}
    >
      <div style={{ fontSize: 13, color: 'var(--text-dim)', marginBottom: 6 }}>
        {t('authSettings.oidc.redirectUriLabel')}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <code
          style={{
            flex: 1,
            fontSize: 13,
            color: 'var(--gold)',
            wordBreak: 'break-all',
            background: 'var(--bg-deep)',
            padding: '6px 10px',
            borderRadius: 6,
          }}
        >
          {data.oidc_redirect_uri}
        </code>
        <button
          type="button"
          onClick={handleCopyRedirect}
          title={t('authSettings.oidc.copy')}
          aria-label={t('authSettings.oidc.copy')}
          style={{
            background: 'none',
            border: 'none',
            cursor: 'pointer',
            color: redirectCopied ? 'var(--green)' : 'var(--text-muted)',
            display: 'flex',
            padding: 6,
          }}
        >
          {redirectCopied ? (
            <LuCircleCheck size={15} aria-hidden="true" />
          ) : (
            <LuCopy size={15} aria-hidden="true" />
          )}
        </button>
        <span role="status" className="visually-hidden">
          {redirectCopied ? t('authSettings.oidc.copied') : ''}
        </span>
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 6, lineHeight: 1.5 }}>
        {t('authSettings.oidc.redirectUriHint')}
      </div>
    </div>
  )
}
