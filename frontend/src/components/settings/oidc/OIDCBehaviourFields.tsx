import { useTranslation } from 'react-i18next'
import { LuLock } from 'react-icons/lu'
import OIDCCheckboxRow from './OIDCCheckboxRow'
import { MATCH_BY_OPTIONS, describedBy } from './oidcSettings'
import { fieldLabelStyle, lockedTagStyle, selectStyle } from './oidcStyles'
import type { OIDCForm } from './useOIDCSettings'

interface OIDCBehaviourFieldsProps {
  form: OIDCForm
}

/**
 * How a sign-in behaves: which existing account it matches, whether the login
 * page goes straight to the provider, and whether new users are registered.
 */
export default function OIDCBehaviourFields({ form }: OIDCBehaviourFieldsProps) {
  const { t } = useTranslation()
  const { isLocked, text, handleSelectChange } = form
  return (
    <>
      {/* Match by */}
      <div style={{ marginBottom: 14 }}>
        <label htmlFor="oidc_match_by" style={fieldLabelStyle}>
          <span id="oidc_match_by-label">{t('authSettings.oidc.matchBy')}</span>
          {isLocked('oidc_match_by') && (
            <span id="oidc_match_by-locked" style={lockedTagStyle}>
              <LuLock size={10} /> {t('authSettings.oidc.envLocked')}
            </span>
          )}
        </label>
        <select
          id="oidc_match_by"
          aria-labelledby="oidc_match_by-label"
          aria-describedby={describedBy('oidc_match_by', isLocked('oidc_match_by'), true)}
          value={text('oidc_match_by') || 'none'}
          onChange={(e) => handleSelectChange('oidc_match_by', e.target.value)}
          disabled={isLocked('oidc_match_by')}
          style={selectStyle}
        >
          {MATCH_BY_OPTIONS.map((m) => (
            <option key={m} value={m}>
              {t(`authSettings.oidc.matchByOptions.${m}`)}
            </option>
          ))}
        </select>
        <div
          id="oidc_match_by-hint"
          style={{
            fontSize: 12,
            color: 'var(--text-muted)',
            marginTop: 4,
            lineHeight: 1.5,
          }}
        >
          {t('authSettings.oidc.matchByHint')}
        </div>
      </div>

      <OIDCCheckboxRow
        form={form}
        name="oidc_auto_launch"
        label={t('authSettings.oidc.autoLaunch')}
        hint={t('authSettings.oidc.autoLaunchHint')}
      />
      <OIDCCheckboxRow
        form={form}
        name="oidc_auto_register"
        label={t('authSettings.oidc.autoRegister')}
        hint={t('authSettings.oidc.autoRegisterHint')}
      />
    </>
  )
}
