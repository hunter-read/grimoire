import { useTranslation } from 'react-i18next'
import { LuEye, LuEyeOff, LuLock } from 'react-icons/lu'
import Spinner from '../../Spinner'
import OIDCSavedTick from './OIDCSavedTick'
import { dangerBtnStyle, fieldLabelStyle, lockedTagStyle, primaryBtnStyle } from './oidcStyles'
import type { OIDCForm } from './useOIDCSettings'

interface OIDCClientSecretFieldProps {
  form: OIDCForm
}

/**
 * The client secret: never shown back, only masked to its length. A new one
 * saves on its own Save button and an existing one can be cleared.
 */
export default function OIDCClientSecretField({ form }: OIDCClientSecretFieldProps) {
  const { t } = useTranslation()
  const {
    data,
    isLocked,
    savingField,
    savedField,
    secretDraft,
    setSecretDraft,
    showSecret,
    setShowSecret,
    secretInputRef,
    handleSaveSecret,
    handleClearSecret,
  } = form
  return (
    // Client secret — masked, set/clear pattern
    <div style={{ marginBottom: 14 }}>
      <label htmlFor="oidc_client_secret" style={fieldLabelStyle}>
        <span id="oidc_client_secret-label">{t('authSettings.oidc.clientSecret')}</span>
        {isLocked('oidc_client_secret') && (
          <span style={lockedTagStyle}>
            <LuLock size={10} /> {t('authSettings.oidc.envLocked')}
          </span>
        )}
        {savingField === 'oidc_client_secret' && <Spinner size={12} />}
        <OIDCSavedTick name="oidc_client_secret" savedField={savedField} size={13} />
      </label>
      {data.oidc_client_secret_set && !secretDraft && !isLocked('oidc_client_secret') && (
        <div
          style={{
            fontSize: 13,
            color: 'var(--text-muted)',
            padding: '7px 10px',
            background: 'var(--bg-deep)',
            border: '1px solid var(--border)',
            borderRadius: 6,
            marginBottom: 6,
            fontFamily: 'monospace',
          }}
        >
          {/* A row of bullets is read as "bullet bullet bullet…". */}
          <span aria-hidden="true">
            {'•'.repeat(Math.min(data.oidc_client_secret_length || 0, 40))}
          </span>
          <span className="sr-only">{t('a11y.settingsAccess.secretIsSet')}</span>
        </div>
      )}
      {!isLocked('oidc_client_secret') && (
        <div style={{ display: 'flex', gap: 8 }}>
          <div style={{ flex: 1, position: 'relative' }}>
            <input
              ref={secretInputRef}
              id="oidc_client_secret"
              type={showSecret ? 'text' : 'password'}
              aria-labelledby="oidc_client_secret-label"
              autoComplete="off"
              spellCheck={false}
              value={secretDraft}
              onChange={(e) => setSecretDraft(e.target.value)}
              placeholder={
                data.oidc_client_secret_set
                  ? t('authSettings.oidc.clientSecretReplace')
                  : t('authSettings.oidc.clientSecretPlaceholder')
              }
              style={{
                width: '100%',
                fontSize: 13,
                padding: '7px 36px 7px 10px',
                boxSizing: 'border-box',
              }}
            />
            <button
              type="button"
              onClick={() => setShowSecret((v) => !v)}
              title={
                showSecret ? t('authSettings.oidc.hideSecret') : t('authSettings.oidc.showSecret')
              }
              aria-label={
                showSecret ? t('authSettings.oidc.hideSecret') : t('authSettings.oidc.showSecret')
              }
              style={{
                position: 'absolute',
                right: 6,
                top: '50%',
                transform: 'translateY(-50%)',
                background: 'none',
                border: 'none',
                cursor: 'pointer',
                color: 'var(--text-muted)',
                display: 'flex',
                padding: 4,
              }}
            >
              {showSecret ? <LuEyeOff size={14} /> : <LuEye size={14} />}
            </button>
          </div>
          <button
            type="button"
            onClick={() => void handleSaveSecret()}
            disabled={!secretDraft || savingField === 'oidc_client_secret'}
            aria-label={t('a11y.settingsAccess.saveSecret')}
            style={{
              ...primaryBtnStyle,
              opacity: !secretDraft ? 0.5 : 1,
              cursor: !secretDraft ? 'default' : 'pointer',
            }}
          >
            {t('common.save')}
          </button>
          {data.oidc_client_secret_set && (
            <button
              type="button"
              onClick={() => void handleClearSecret()}
              disabled={savingField === 'oidc_client_secret'}
              aria-label={t('a11y.settingsAccess.clearSecret')}
              style={dangerBtnStyle}
            >
              {t('common.clear')}
            </button>
          )}
        </div>
      )}
      {isLocked('oidc_client_secret') && (
        <div
          style={{
            fontSize: 13,
            color: 'var(--text-muted)',
            padding: '7px 10px',
            background: 'var(--bg-deep)',
            border: '1px solid var(--border)',
            borderRadius: 6,
            fontFamily: 'monospace',
          }}
        >
          {/* A row of bullets is read as "bullet bullet bullet…". */}
          <span aria-hidden="true">
            {'•'.repeat(Math.min(data.oidc_client_secret_length || 0, 40))}
          </span>
          <span className="sr-only">{t('a11y.settingsAccess.secretIsSet')}</span>
        </div>
      )}
    </div>
  )
}
