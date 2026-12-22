import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { LuPlus } from 'react-icons/lu'
import type { ConnectorInfo } from '../../api/connectors'
import ConnectionRow from './ConnectionRow'
import KeyForm from './KeyForm'
import { hostOf } from './names'
import { buttonStyle, hintStyle, subheadingStyle } from './styles'

export interface ConnectorCardProps {
  connector: ConnectorInfo
  /** An admin is pointed to where this server's own address is set. */
  isAdmin: boolean
  onChanged: () => Promise<void>
}

/**
 * One service under Settings → Connections: the person's key for this
 * server's own copy of it, and any servers of their own they have added.
 *
 * Keys are write-only. Once saved, each is sealed on the server and only its
 * last characters come back, so a key field always starts empty.
 */
export default function ConnectorCard({ connector, isAdmin, onChanged }: ConnectorCardProps) {
  const { t } = useTranslation()
  const [adding, setAdding] = useState(false)
  const service = { service: connector.name }
  const server = connector.connections.find((c) => c.uses_instance)
  const own = connector.connections.filter((c) => !c.uses_instance)
  const serverAddress = connector.instance_public_address || connector.instance_address

  const serverSection = () => {
    if (connector.fixed_address) {
      const only = connector.connections[0]
      return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h5 style={subheadingStyle}>{t('connectors.settings.yourKey', service)}</h5>
          {only ? (
            <ConnectionRow connector={connector} connection={only} onChanged={onChanged} />
          ) : (
            <KeyForm connector={connector} mode="fixed" onSaved={onChanged} />
          )}
        </div>
      )
    }
    if (!connector.instance_address) {
      if (isAdmin) {
        return (
          <p style={{ ...hintStyle, marginTop: 0 }}>
            <Link to="/settings/addons#connector-servers">
              {t('connectors.settings.noServerAdmin', service)}
            </Link>
          </p>
        )
      }
      if (!connector.user_addresses) {
        return (
          <p style={{ ...hintStyle, marginTop: 0 }}>{t('connectors.settings.noServer', service)}</p>
        )
      }
      return null
    }
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div>
          <h5 style={subheadingStyle}>{t('connectors.settings.serverHeading', service)}</h5>
          {serverAddress && (
            <div style={{ ...hintStyle, marginTop: 2 }}>{hostOf(serverAddress)}</div>
          )}
        </div>
        {server ? (
          <ConnectionRow connector={connector} connection={server} onChanged={onChanged} />
        ) : (
          <KeyForm connector={connector} mode="server" onSaved={onChanged} />
        )}
      </div>
    )
  }

  // Your own servers: offered while the admin allows them, and still listed
  // after they stop, so a saved one can be removed.
  const showOwn = !connector.fixed_address && (connector.user_addresses || own.length > 0)

  return (
    <section
      aria-labelledby={`connector-${connector.id}`}
      style={{
        border: '1px solid var(--border)',
        borderRadius: 8,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 18,
      }}
    >
      <div>
        <h4 id={`connector-${connector.id}`} style={{ margin: 0, fontSize: 15 }}>
          {connector.name}
        </h4>
        {connector.description && (
          <p style={{ ...hintStyle, marginTop: 4 }}>{connector.description}</p>
        )}
      </div>

      {serverSection()}

      {showOwn && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h5 style={subheadingStyle}>{t('connectors.settings.ownHeading', service)}</h5>
          {own.map((c) => (
            <ConnectionRow key={c.id} connector={connector} connection={c} onChanged={onChanged} />
          ))}
          {connector.user_addresses &&
            (adding ? (
              <KeyForm
                connector={connector}
                mode="own"
                onSaved={async () => {
                  setAdding(false)
                  await onChanged()
                }}
                onCancel={() => setAdding(false)}
              />
            ) : (
              <div>
                <button type="button" onClick={() => setAdding(true)} style={buttonStyle(false)}>
                  <LuPlus size={13} aria-hidden="true" />
                  {t('connectors.settings.add', service)}
                </button>
              </div>
            ))}
        </div>
      )}
    </section>
  )
}
