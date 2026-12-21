import { useTranslation } from 'react-i18next'
import Spinner from '../Spinner'
import ConnectorCard from './ConnectorCard'
import useConnectors from './useConnectors'

export interface ConnectorsSectionProps {
  isAdmin: boolean
}

/**
 * Other services this server can send to - virtual tabletops and the like,
 * each a connector add-on - and the user's own key for each.
 */
export default function ConnectorsSection({ isAdmin }: ConnectorsSectionProps) {
  const { t } = useTranslation()
  const { connectors, reload } = useConnectors()
  return (
    <div>
      <h3 style={{ marginBottom: 6 }}>{t('connectors.settings.title')}</h3>
      <p style={{ fontSize: 14, color: 'var(--text-dim)', marginBottom: 20, lineHeight: 1.6 }}>
        {t('connectors.settings.description')}
      </p>
      {connectors === null ? (
        <Spinner size={16} />
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {connectors.map((c) => (
            <ConnectorCard key={c.id} connector={c} isAdmin={isAdmin} onChanged={reload} />
          ))}
        </div>
      )}
    </div>
  )
}
