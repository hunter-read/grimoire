import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuCircleCheck, LuExternalLink, LuTriangleAlert } from 'react-icons/lu'
import { connectors as connectorsApi, type ConnectorInfo } from '../../api/connectors'
import Spinner from '../Spinner'
import { buttonStyle, errorStyle, hintStyle, inputStyle, labelStyle } from './styles'

export interface ConnectorCardProps {
  connector: ConnectorInfo
  isAdmin: boolean
  /** The connector as the server now has it, after a change here. */
  onChanged: () => Promise<void>
}

type AddressMode = 'instance' | 'own'

/**
 * One service a connector add-on reaches: the user's key for it, and for an
 * admin, the server's own address for it.
 *
 * The key is write-only. Once saved it is sealed on the server and only its
 * last characters ever come back, so the field is always empty and pasting a
 * new key replaces the old one.
 */
export default function ConnectorCard({ connector, isAdmin, onChanged }: ConnectorCardProps) {
  const { t } = useTranslation()
  const conn = connector.connection
  const canUseInstance = Boolean(connector.instance_address) || connector.fixed_address
  const [mode, setMode] = useState<AddressMode>(
    conn && !conn.uses_instance && !connector.fixed_address
      ? 'own'
      : canUseInstance
        ? 'instance'
        : 'own'
  )
  const [address, setAddress] = useState(conn && !conn.uses_instance ? conn.address : '')
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState<'' | 'save' | 'test' | 'remove' | 'admin'>('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [instance, setInstance] = useState(connector.instance_address ?? '')
  const [allowOwn, setAllowOwn] = useState(connector.user_addresses)
  const [publicAddress, setPublicAddress] = useState(connector.instance_public_address ?? '')
  // The server's settings may change under the card (an admin saving them,
  // or a reload after a save); follow them.
  useEffect(() => {
    setInstance(connector.instance_address ?? '')
    setAllowOwn(connector.user_addresses)
    setPublicAddress(connector.instance_public_address ?? '')
  }, [connector.instance_address, connector.user_addresses, connector.instance_public_address])
  // What people are told the server's address is: the one they can open, not
  // a Docker address only Grimoire reaches.
  const shownInstance = connector.instance_public_address || connector.instance_address
  // Which address a save uses: your own only while own addresses are allowed,
  // the server's only while it has one. A saved own address the admin has
  // since turned off is replaced by the server's when the key is saved again.
  const usesOwn =
    !connector.fixed_address && connector.user_addresses && (mode === 'own' || !canUseInstance)

  const run = async (what: typeof busy, action: () => Promise<unknown>, done: string) => {
    setBusy(what)
    setError('')
    setNotice('')
    try {
      await action()
      await onChanged()
      setNotice(done)
    } catch (e) {
      setError((e as Error | undefined)?.message || t('common.error'))
    } finally {
      setBusy('')
    }
  }

  const save = () =>
    run(
      'save',
      async () => {
        await connectorsApi.saveConnection(connector.id, {
          key,
          address: usesOwn ? address : null,
        })
        setKey('')
      },
      t('connectors.settings.saved', { service: connector.name })
    )

  const name = { service: connector.name }
  const keyLabel = connector.key_label || t('connectors.settings.key')
  const showModes = !connector.fixed_address && canUseInstance && connector.user_addresses

  return (
    <section
      aria-labelledby={`connector-${connector.id}`}
      style={{
        border: '1px solid var(--border)',
        borderRadius: 8,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 12,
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

      {conn && (
        <div role="status" style={{ fontSize: 13, lineHeight: 1.6 }}>
          {conn.problem ? (
            <span
              style={{
                display: 'inline-flex',
                gap: 6,
                alignItems: 'center',
                color: 'var(--danger)',
              }}
            >
              <LuTriangleAlert size={14} aria-hidden="true" />
              {t(`connectors.problems.${conn.problem}`, name)}
            </span>
          ) : (
            <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
              <LuCircleCheck size={14} aria-hidden="true" style={{ color: 'var(--success)' }} />
              {t('connectors.settings.connected', { address: conn.address })}
            </span>
          )}
          <div style={{ color: 'var(--text-dim)' }}>
            {conn.key_hint
              ? t('connectors.settings.keyEnding', { hint: conn.key_hint })
              : t('connectors.settings.keySaved')}
            {conn.account
              ? ` · ${t('connectors.settings.account', { account: conn.account })}`
              : ''}
          </div>
        </div>
      )}

      {showModes && (
        <fieldset style={{ border: 'none', padding: 0, margin: 0 }}>
          <legend style={labelStyle}>{t('connectors.settings.where', name)}</legend>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
            <input
              type="radio"
              name={`connector-mode-${connector.id}`}
              checked={mode === 'instance'}
              onChange={() => setMode('instance')}
            />
            {t('connectors.settings.instance', { address: shownInstance })}
          </label>
          <label
            style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, marginTop: 4 }}
          >
            <input
              type="radio"
              name={`connector-mode-${connector.id}`}
              checked={mode === 'own'}
              onChange={() => setMode('own')}
            />
            {t('connectors.settings.own', name)}
          </label>
        </fieldset>
      )}
      {!connector.fixed_address && !showModes && canUseInstance && (
        <p style={{ ...hintStyle, marginTop: 0 }}>
          {t('connectors.settings.instance', { address: shownInstance })}
        </p>
      )}

      {usesOwn && (
        <div>
          <label htmlFor={`connector-address-${connector.id}`} style={labelStyle}>
            {connector.address_label || t('connectors.settings.address')}
          </label>
          <input
            id={`connector-address-${connector.id}`}
            type="url"
            inputMode="url"
            autoComplete="url"
            placeholder={connector.address_placeholder || 'https://'}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            style={inputStyle}
          />
          <p style={hintStyle}>{t('connectors.settings.ownHint')}</p>
        </div>
      )}
      {!canUseInstance && !connector.user_addresses && (
        <p style={hintStyle}>{t('connectors.settings.noAddress', name)}</p>
      )}

      <div>
        <label htmlFor={`connector-key-${connector.id}`} style={labelStyle}>
          {conn ? t('connectors.settings.replaceKey', { label: keyLabel }) : keyLabel}
        </label>
        <input
          id={`connector-key-${connector.id}`}
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          style={inputStyle}
        />
        {connector.key_help && <p style={hintStyle}>{connector.key_help}</p>}
        {connector.key_help_url && (
          <a
            href={connector.key_help_url}
            target="_blank"
            rel="noopener noreferrer"
            style={{ ...hintStyle, display: 'inline-flex', gap: 4, alignItems: 'center' }}
          >
            <LuExternalLink size={12} aria-hidden="true" />
            {t('connectors.settings.makeKey', name)}
          </a>
        )}
        <p style={hintStyle}>{t('connectors.settings.sealed')}</p>
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          onClick={() => void save()}
          disabled={Boolean(busy) || !key.trim()}
          style={buttonStyle(true, Boolean(busy) || !key.trim())}
        >
          {busy === 'save' && <Spinner size={13} />}
          {t('connectors.settings.save')}
        </button>
        {conn && (
          <>
            <button
              type="button"
              onClick={() =>
                void run(
                  'test',
                  () => connectorsApi.testConnection(connector.id),
                  t('connectors.settings.works', name)
                )
              }
              disabled={Boolean(busy)}
              style={buttonStyle(false, Boolean(busy))}
            >
              {busy === 'test' && <Spinner size={13} />}
              {t('connectors.settings.test')}
            </button>
            <button
              type="button"
              onClick={() =>
                void run(
                  'remove',
                  () => connectorsApi.removeConnection(connector.id),
                  t('connectors.settings.removed', name)
                )
              }
              disabled={Boolean(busy)}
              style={buttonStyle(false, Boolean(busy))}
            >
              {busy === 'remove' && <Spinner size={13} />}
              {t('connectors.settings.remove')}
            </button>
          </>
        )}
      </div>
      {error && (
        <p role="alert" style={errorStyle}>
          {error}
        </p>
      )}
      {notice && !error && (
        <p role="status" style={hintStyle}>
          {notice}
        </p>
      )}

      {isAdmin && !connector.fixed_address && (
        <div
          style={{
            borderTop: '1px solid var(--border)',
            paddingTop: 12,
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          <div>
            <label htmlFor={`connector-instance-${connector.id}`} style={labelStyle}>
              {t('connectors.admin.address', name)}
            </label>
            <input
              id={`connector-instance-${connector.id}`}
              type="url"
              placeholder="http://cozyvtt-backend:4000"
              value={instance}
              disabled={Boolean(connector.instance_address_pinned)}
              onChange={(e) => setInstance(e.target.value)}
              style={inputStyle}
            />
            <p style={hintStyle}>
              {connector.instance_address_pinned
                ? t('connectors.admin.pinned')
                : t('connectors.admin.addressHint')}
            </p>
          </div>
          <div>
            <label htmlFor={`connector-public-${connector.id}`} style={labelStyle}>
              {t('connectors.admin.publicAddress', name)}
            </label>
            <input
              id={`connector-public-${connector.id}`}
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
                : t('connectors.admin.publicAddressHint', name)}
            </p>
          </div>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
            <input
              type="checkbox"
              checked={allowOwn}
              onChange={(e) => setAllowOwn(e.target.checked)}
            />
            {t('connectors.admin.allowOwn', name)}
          </label>
          <div>
            <button
              type="button"
              onClick={() =>
                void run(
                  'admin',
                  () =>
                    connectorsApi.updateSettings(connector.id, {
                      instance_address: connector.instance_address_pinned ? undefined : instance,
                      instance_public_address: connector.instance_public_address_pinned
                        ? undefined
                        : publicAddress,
                      allow_user_addresses: allowOwn,
                    }),
                  t('connectors.admin.saved')
                )
              }
              disabled={Boolean(busy)}
              style={buttonStyle(false, Boolean(busy))}
            >
              {busy === 'admin' && <Spinner size={13} />}
              {t('connectors.admin.save')}
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
