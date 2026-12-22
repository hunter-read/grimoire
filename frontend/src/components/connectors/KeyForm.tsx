import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuExternalLink } from 'react-icons/lu'
import { connectors as connectorsApi, type ConnectorInfo } from '../../api/connectors'
import Spinner from '../Spinner'
import { buttonStyle, errorStyle, hintStyle, inputStyle, labelStyle, panelStyle } from './styles'

export interface KeyFormProps {
  connector: ConnectorInfo
  /**
   * `server`: a key for this server's own address. `own`: one of the
   * person's own servers, with its address and a name. `fixed`: a service with
   * one address of its own.
   */
  mode: 'server' | 'own' | 'fixed'
  onSaved: () => Promise<void>
  /** Shown as a Cancel button when given, for a form opened on demand. */
  onCancel?: () => void
}

/**
 * Saves a key for one server of a service. The server checks it there before
 * keeping it, encrypted, so a typo or a key for another server is caught now.
 */
export default function KeyForm({ connector, mode, onSaved, onCancel }: KeyFormProps) {
  const { t } = useTranslation()
  const [name, setName] = useState('')
  const [address, setAddress] = useState('')
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const own = mode === 'own'
  const id = `connector-${mode}-${connector.id}`
  const keyLabel = connector.key_label || t('connectors.settings.key')
  const service = { service: connector.name }
  // A server being added has no key page to link to yet: the link is never
  // built from what is typed. The add-on's own hint says where to look, and
  // once saved, the server names the page. A full URL the add-on gives is fine.
  const helpUrl = own
    ? connector.key_help_path
      ? ''
      : connector.key_help_url
    : connector.key_help_url
  const ready = Boolean(key.trim()) && (!own || Boolean(address.trim()))

  const save = async () => {
    setBusy(true)
    setError('')
    try {
      await connectorsApi.saveConnection(connector.id, {
        key,
        address: own ? address : null,
        ...(own ? { label: name } : {}),
      })
      setKey('')
      await onSaved()
    } catch (e) {
      setError((e as Error | undefined)?.message || t('common.error'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={own ? panelStyle : { display: 'flex', flexDirection: 'column', gap: 10 }}>
      {own && (
        <>
          <p style={{ ...hintStyle, marginTop: 0 }}>{t('connectors.settings.ownIntro', service)}</p>
          <div>
            <label htmlFor={`${id}-name`} style={labelStyle}>
              {t('connectors.settings.name')}
            </label>
            <input
              id={`${id}-name`}
              value={name}
              maxLength={100}
              placeholder={t('connectors.settings.namePlaceholder')}
              onChange={(e) => setName(e.target.value)}
              style={inputStyle}
            />
          </div>
          <div>
            <label htmlFor={`${id}-address`} style={labelStyle}>
              {connector.address_label || t('connectors.settings.address')}
            </label>
            <input
              id={`${id}-address`}
              type="url"
              placeholder={connector.address_placeholder || 'https://'}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              style={inputStyle}
            />
          </div>
        </>
      )}
      <div>
        <label htmlFor={`${id}-key`} style={labelStyle}>
          {keyLabel}
        </label>
        <input
          id={`${id}-key`}
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          style={inputStyle}
        />
        {connector.key_help && <p style={hintStyle}>{connector.key_help}</p>}
        {helpUrl && (
          <a
            href={helpUrl}
            target="_blank"
            rel="noopener noreferrer"
            style={{ ...hintStyle, display: 'inline-flex', gap: 4, alignItems: 'center' }}
          >
            <LuExternalLink size={12} aria-hidden="true" />
            {t('connectors.settings.makeKey', service)}
          </a>
        )}
        <p style={hintStyle}>{t('connectors.settings.sealed')}</p>
      </div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          onClick={() => void save()}
          disabled={busy || !ready}
          style={buttonStyle(true, busy || !ready)}
        >
          {busy && <Spinner size={13} />}
          {t('connectors.settings.save')}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} disabled={busy} style={buttonStyle(false, busy)}>
            {t('common.cancel')}
          </button>
        )}
      </div>
      {error && (
        <p role="alert" style={errorStyle}>
          {error}
        </p>
      )}
    </div>
  )
}
