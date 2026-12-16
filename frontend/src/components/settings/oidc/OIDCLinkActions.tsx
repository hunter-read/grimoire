import { useTranslation } from 'react-i18next'
import { fieldLabelStyle } from './oidcStyles'
import OIDCLinkAction from './OIDCLinkAction'

/**
 * What to do with accounts linked through another issuer after the provider
 * changes: until an admin picks, a sign-in whose subject is linked that way and
 * that matches nothing else is refused.
 */
export default function OIDCLinkActions() {
  const { t } = useTranslation()
  return (
    <div style={{ marginTop: 14 }}>
      <div style={fieldLabelStyle}>{t('authSettings.oidc.linksTitle')}</div>
      <div style={{ fontSize: 12, color: 'var(--text-muted)', margin: '0 0 8px', lineHeight: 1.5 }}>
        {t('authSettings.oidc.linksHint')}
      </div>
      <OIDCLinkAction action="keep" />
      <OIDCLinkAction action="forget" />
    </div>
  )
}
