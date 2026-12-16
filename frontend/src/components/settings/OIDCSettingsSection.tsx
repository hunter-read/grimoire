import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LuTriangleAlert } from 'react-icons/lu'
import Spinner from '../Spinner'
import OIDCButtonAppearance from './OIDCButtonAppearance'
import SettingsLoadError from './SettingsLoadError'
import { failureMessage } from './useInstantSettings'
import OIDCBehaviourFields from './oidc/OIDCBehaviourFields'
import OIDCCheckboxRow from './oidc/OIDCCheckboxRow'
import OIDCClientSecretField from './oidc/OIDCClientSecretField'
import OIDCFieldRow from './oidc/OIDCFieldRow'
import OIDCLinkActions from './oidc/OIDCLinkActions'
import OIDCProviderFields from './oidc/OIDCProviderFields'
import OIDCRedirectUri from './oidc/OIDCRedirectUri'
import { field } from './oidc/oidcSettings'
import { subheadingStyle } from './oidc/oidcStyles'
import { useOIDCSettings } from './oidc/useOIDCSettings'

export default function OIDCSettingsSection() {
  const { t } = useTranslation()
  const form = useOIDCSettings()

  if (!form.data)
    return form.loadError ? (
      <SettingsLoadError
        message={failureMessage(form.loadError, t, 'load')}
        onRetry={form.reload}
      />
    ) : (
      <Spinner size={20} />
    )

  const { data, draft, setData, error } = form
  // Until OIDC is turned on, only what's needed to decide (and the redirect
  // URI to register with the provider) is shown; the rest follows the toggle.
  const enabled = 'oidc_enabled' in draft ? !!draft.oidc_enabled : !!data.oidc_enabled
  // Read defensively: older servers don't send it.
  const configured = field(data, 'oidc_configured') !== false

  const subBlock = (title: string, children: ReactNode) => (
    <div style={{ marginTop: 28 }}>
      <h4 style={subheadingStyle}>{title}</h4>
      {children}
    </div>
  )

  return (
    <div>
      <h3 style={{ marginBottom: 6 }}>{t('authSettings.oidc.title')}</h3>
      <p style={{ fontSize: 14, color: 'var(--text-dim)', marginBottom: 20, lineHeight: 1.6 }}>
        {t('authSettings.oidc.description')}
      </p>

      <OIDCCheckboxRow
        form={form}
        name="oidc_enabled"
        label={t('authSettings.oidc.enable')}
        hint={t('authSettings.oidc.enableHint')}
      />

      {/* Redirect URI display */}
      <OIDCRedirectUri form={form} />

      {enabled && (
        <>
          {!configured && (
            <p
              style={{
                display: 'flex',
                alignItems: 'flex-start',
                gap: 8,
                fontSize: 14,
                lineHeight: 1.5,
                color: 'var(--warning)',
                margin: '0 0 8px',
              }}
            >
              <LuTriangleAlert
                size={16}
                aria-hidden="true"
                style={{ flexShrink: 0, marginTop: 2 }}
              />
              {t('authSettings.oidc.notConfigured')}
            </p>
          )}

          {subBlock(t('authSettings.oidc.groups.provider'), <OIDCProviderFields form={form} />)}

          {subBlock(
            t('authSettings.oidc.groups.client'),
            <>
              <OIDCFieldRow
                form={form}
                name="oidc_client_id"
                label={t('authSettings.oidc.clientId')}
              />
              <OIDCClientSecretField form={form} />
            </>
          )}

          {/* The button's text, colours, radius and icon, with a live preview. */}
          <div style={{ marginTop: 28 }}>
            <OIDCButtonAppearance data={data} onSaved={setData} />
          </div>

          {subBlock(
            t('authSettings.oidc.groups.roles'),
            <>
              <OIDCFieldRow
                form={form}
                name="oidc_groups_claim"
                label={t('authSettings.oidc.groupsClaim')}
                hint={t('authSettings.oidc.groupsClaimHint')}
              />
              <OIDCFieldRow
                form={form}
                name="oidc_admin_group"
                label={t('authSettings.oidc.adminGroup')}
                placeholder="admin"
              />
              <OIDCFieldRow
                form={form}
                name="oidc_gm_group"
                label={t('authSettings.oidc.gmGroup')}
                placeholder="gm"
              />
              <OIDCFieldRow
                form={form}
                name="oidc_player_group"
                label={t('authSettings.oidc.playerGroup')}
                placeholder="player"
                hint={t('authSettings.oidc.roleGroupsHint')}
              />
              <OIDCFieldRow
                form={form}
                name="oidc_permissions_claim"
                label={t('authSettings.oidc.permissionsClaim')}
                hint={t('authSettings.oidc.permissionsClaimHint')}
              />
            </>
          )}

          {subBlock(
            t('authSettings.oidc.groups.behaviour'),
            <>
              <OIDCBehaviourFields form={form} />
              <OIDCLinkActions />
            </>
          )}
        </>
      )}

      {error && (
        <div role="alert" style={{ marginTop: 10, fontSize: 13, color: 'var(--red)' }}>
          {error}
        </div>
      )}
    </div>
  )
}
