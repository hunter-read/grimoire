import { useTranslation } from 'react-i18next'
import Spinner from '../Spinner'
import ConnectorServerCard from './ConnectorServerCard'
import useConnectors from './useConnectors'

/**
 * Server settings for the installed connector add-ons: where this server's
 * own copy of each service is. Admins only; each person's keys are theirs,
 * under Settings → Connections.
 */
export default function ConnectorServersSection() {
  const { t } = useTranslation()
  const { connectors, reload } = useConnectors()
  // A service with one address of its own has nothing to set.
  const configurable = (connectors ?? []).filter((c) => !c.fixed_address)
  return (
    <div>
      <h3 style={{ marginBottom: 6 }}>{t('connectors.admin.title')}</h3>
      <p style={{ fontSize: 14, color: 'var(--text-dim)', marginBottom: 20, lineHeight: 1.6 }}>
        {t('connectors.admin.description')}
      </p>
      {connectors === null ? (
        <Spinner size={16} />
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {configurable.map((c) => (
            <ConnectorServerCard key={c.id} connector={c} onChanged={reload} />
          ))}
        </div>
      )}
    </div>
  )
}
