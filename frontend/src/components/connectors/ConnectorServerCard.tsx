import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { connectors as connectorsApi, type ConnectorInfo } from '../../api/connectors'
import Spinner from '../Spinner'
import { buttonStyle, errorStyle, hintStyle, inputStyle, labelStyle } from './styles'

export interface ConnectorServerCardProps {
  connector: ConnectorInfo
  onChanged: () => Promise<void>
}

/**
 * An admin's settings for one service: where this server's own copy of it
 * is, where people open it, and whether people may add servers of their own.
 * Keys are not set here: each person adds theirs under Settings → Connections.
 */
export default function ConnectorServerCard({ connector, onChanged }: ConnectorServerCardProps) {
  const { t } = useTranslation()
  const [address, setAddress] = useState(connector.instance_address ?? '')
  const [publicAddress, setPublicAddress] = useState(connector.instance_public_address ?? '')
  const [allowOthers, setAllowOthers] = useState(connector.user_addresses)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  // Follow the server's values when they change under the card (a reload).
  useEffect(() => {
    setAddress(connector.instance_address ?? '')
    setPublicAddress(connector.instance_public_address ?? '')
    setAllowOthers(connector.user_addresses)
  }, [connector.instance_address, connector.instance_public_address, connector.user_addresses])
  const service = { service: connector.name }
  const id = `connector-server-${connector.id}`

  const save = async () => {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await connectorsApi.updateSettings(connector.id, {
        instance_address: connector.instance_address_pinned ? undefined : address,
        instance_public_address: connector.instance_public_address_pinned
          ? undefined
          : publicAddress,
        allow_user_addresses: allowOthers,
      })
      await onChanged()
      setNotice(t('connectors.admin.saved'))
    } catch (e) {
      setError((e as Error | undefined)?.message || t('common.error'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-labelledby={id}
      style={{
        border: '1px solid var(--border)',
        borderRadius: 8,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 14,
      }}
    >
      <h4 id={id} style={{ margin: 0, fontSize: 15 }}>
        {connector.name}
      </h4>
      <div>
        <label htmlFor={`${id}-address`} style={labelStyle}>
          {t('connectors.admin.address', service)}
        </label>
        <input
          id={`${id}-address`}
          type="url"
          placeholder="http://cozyvtt-backend:4000"
          value={address}
          disabled={Boolean(connector.instance_address_pinned)}
          onChange={(e) => setAddress(e.target.value)}
          style={inputStyle}
        />
        <p style={hintStyle}>
          {connector.instance_address_pinned
            ? t('connectors.admin.pinned')
            : t('connectors.admin.addressHint')}
        </p>
      </div>
      <div>
        <label htmlFor={`${id}-public`} style={labelStyle}>
          {t('connectors.admin.publicAddress', service)}
        </label>
        <input
          id={`${id}-public`}
          type="url"
          placeholder="https://vtt.example.com"
          value={publicAddress}
          disabled={Boolean(connector.instance_public_address_pinned)}
          onChange={(e) => setPublicAddress(e.target.value)}
          style={inputStyle}
        />
        <p style={hintStyle}>
          {connector.instance_public_address_pinned
            ? t('connectors.admin.pinned')
            : t('connectors.admin.publicAddressHint', service)}
        </p>
      </div>
      <div>
        <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
          <input
            type="checkbox"
            checked={allowOthers}
            onChange={(e) => setAllowOthers(e.target.checked)}
          />
          {t('connectors.admin.allowOthers', service)}
        </label>
        <p style={{ ...hintStyle, paddingLeft: 24 }}>{t('connectors.admin.allowOthersHint')}</p>
      </div>
      <div>
        <button
          type="button"
          onClick={() => void save()}
          disabled={busy}
          style={buttonStyle(true, busy)}
        >
          {busy && <Spinner size={13} />}
          {t('connectors.admin.save')}
        </button>
      </div>
      {error && (
        <p role="alert" style={errorStyle}>
          {error}
        </p>
      )}
      {notice && !error && (
        <p role="status" style={{ ...hintStyle, marginTop: 0 }}>
          {notice}
        </p>
      )}
    </section>
  )
}
