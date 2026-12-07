import { useTranslation } from 'react-i18next'
import { LuLock, LuRefreshCw } from 'react-icons/lu'
import Spinner from '../../Spinner'
import OIDCFieldRow from './OIDCFieldRow'
import OIDCSavedTick from './OIDCSavedTick'
import { SIGNING_ALGS, describedBy } from './oidcSettings'
import { fieldLabelStyle, lockedTagStyle, primaryBtnStyle, selectStyle } from './oidcStyles'
import type { OIDCForm } from './useOIDCSettings'

interface OIDCProviderFieldsProps {
  form: OIDCForm
}

/**
 * The identity provider: its issuer URL (with Autopopulate from the discovery
 * document), its endpoints, and the ID token signing algorithm.
 */
export default function OIDCProviderFields({ form }: OIDCProviderFieldsProps) {
  const { t } = useTranslation()
  const {
    isLocked,
    text,
    setDraft,
    savingField,
    savedField,
    discovering,
    discoverError,
    discoverStatus,
    handleStringBlur,
    handleSelectChange,
    handleDiscover,
  } = form
  const signingAlg = text('oidc_signing_alg') || 'RS256'
  const signingAlgSupported = SIGNING_ALGS.includes(signingAlg)
  return (
    <>
      {/* Issuer URL with Autopopulate */}
      <div style={{ marginBottom: 14 }}>
        <label htmlFor="oidc_issuer_url" style={fieldLabelStyle}>
          <span id="oidc_issuer_url-label">{t('authSettings.oidc.issuerUrl')}</span>
          {isLocked('oidc_issuer_url') && (
            <span id="oidc_issuer_url-locked" style={lockedTagStyle}>
              <LuLock size={10} /> {t('authSettings.oidc.envLocked')}
            </span>
          )}
          {savingField === 'oidc_issuer_url' && <Spinner size={12} />}
          <OIDCSavedTick name="oidc_issuer_url" savedField={savedField} size={13} />
        </label>
        <div style={{ display: 'flex', gap: 8 }}>
          <input
            id="oidc_issuer_url"
            // text, not url: a url field trims what is typed, which
            // would hide the "needs an issuer" check from a blank entry.
            type="text"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            aria-labelledby="oidc_issuer_url-label"
            aria-describedby={describedBy('oidc_issuer_url', isLocked('oidc_issuer_url'), true)}
            aria-invalid={discoverError ? true : undefined}
            aria-errormessage={discoverError ? 'oidc_issuer_url-error' : undefined}
            value={text('oidc_issuer_url')}
            onChange={(e) => setDraft((d) => ({ ...d, oidc_issuer_url: e.target.value }))}
            onBlur={() => handleStringBlur('oidc_issuer_url')}
            disabled={isLocked('oidc_issuer_url')}
            placeholder="https://idp.example.com/realms/main"
            style={{
              flex: 1,
              fontSize: 13,
              padding: '7px 10px',
              background: isLocked('oidc_issuer_url') ? 'var(--bg-deep)' : 'var(--bg-input)',
            }}
          />
          <button
            type="button"
            onClick={() => {
              if (!discovering) void handleDiscover()
            }}
            // Not disabled mid-request: that would drop the focus it has.
            disabled={!text('oidc_issuer_url')}
            aria-disabled={discovering || undefined}
            style={{
              ...primaryBtnStyle,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
              opacity: discovering || !text('oidc_issuer_url') ? 0.6 : 1,
              cursor: discovering || !text('oidc_issuer_url') ? 'default' : 'pointer',
            }}
            title={t('authSettings.oidc.autopopulateTitle')}
          >
            <LuRefreshCw size={13} />{' '}
            {discovering
              ? t('authSettings.oidc.autopopulating')
              : t('authSettings.oidc.autopopulate')}
          </button>
        </div>
        {discoverError && (
          <div
            id="oidc_issuer_url-error"
            role="alert"
            style={{ fontSize: 12, color: 'var(--red)', marginTop: 6 }}
          >
            {discoverError}
          </div>
        )}
        <div className="sr-only" role="status">
          {discoverStatus}
        </div>
        <div
          id="oidc_issuer_url-hint"
          style={{
            fontSize: 12,
            color: 'var(--text-muted)',
            marginTop: 4,
            lineHeight: 1.5,
          }}
        >
          {t('authSettings.oidc.issuerUrlHint')}
        </div>
      </div>

      <OIDCFieldRow
        form={form}
        name="oidc_token_issuer"
        label={t('authSettings.oidc.tokenIssuer')}
      />
      <OIDCFieldRow
        form={form}
        name="oidc_authorization_endpoint"
        label={t('authSettings.oidc.authorizationEndpoint')}
      />
      <OIDCFieldRow
        form={form}
        name="oidc_token_endpoint"
        label={t('authSettings.oidc.tokenEndpoint')}
      />
      <OIDCFieldRow
        form={form}
        name="oidc_userinfo_endpoint"
        label={t('authSettings.oidc.userinfoEndpoint')}
      />
      <OIDCFieldRow form={form} name="oidc_jwks_uri" label={t('authSettings.oidc.jwksUri')} />
      <OIDCFieldRow
        form={form}
        name="oidc_end_session_endpoint"
        label={t('authSettings.oidc.endSessionEndpoint')}
        hint={t('authSettings.oidc.endSessionHint')}
      />
      {/* Signing alg */}
      <div style={{ marginBottom: 14 }}>
        <label htmlFor="oidc_signing_alg" style={fieldLabelStyle}>
          <span id="oidc_signing_alg-label">{t('authSettings.oidc.signingAlg')}</span>
          {isLocked('oidc_signing_alg') && (
            <span id="oidc_signing_alg-locked" style={lockedTagStyle}>
              <LuLock size={10} /> {t('authSettings.oidc.envLocked')}
            </span>
          )}
        </label>
        <select
          id="oidc_signing_alg"
          aria-labelledby="oidc_signing_alg-label"
          aria-describedby={describedBy(
            'oidc_signing_alg',
            isLocked('oidc_signing_alg'),
            !signingAlgSupported
          )}
          aria-invalid={!signingAlgSupported || undefined}
          value={signingAlg}
          onChange={(e) => handleSelectChange('oidc_signing_alg', e.target.value)}
          disabled={isLocked('oidc_signing_alg')}
          style={selectStyle}
        >
          {/* A value saved before it stopped being offered (HS256), shown as
              what it is rather than silently as the first option. */}
          {!signingAlgSupported && (
            <option value={signingAlg} disabled>
              {t('authSettings.oidc.signingAlgUnsupported', { alg: signingAlg })}
            </option>
          )}
          {SIGNING_ALGS.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
        {!signingAlgSupported && (
          <div
            id="oidc_signing_alg-hint"
            style={{ fontSize: 12, color: 'var(--red)', marginTop: 4, lineHeight: 1.5 }}
          >
            {t('authSettings.oidc.signingAlgUnsupportedHint')}
          </div>
        )}
      </div>
    </>
  )
}
