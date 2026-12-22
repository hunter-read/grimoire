import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuCircleCheck, LuExternalLink, LuTriangleAlert } from 'react-icons/lu'
import {
  connectors as connectorsApi,
  type ConnectorConnection,
  type ConnectorInfo,
} from '../../api/connectors'
import Spinner from '../Spinner'
import { hostOf, serverName } from './names'
import { buttonStyle, errorStyle, hintStyle, inputStyle, labelStyle, panelStyle } from './styles'

type Busy = '' | 'test' | 'key' | 'name' | 'remove'

export interface ConnectionRowProps {
  connector: ConnectorInfo
  connection: ConnectorConnection
  onChanged: () => Promise<void>
}

/**
 * One saved key: whether it works, and what can be done with it. One of the
 * person's own servers also shows its name and address and can be renamed;
 * the server's own is named by the heading above it.
 */
export default function ConnectionRow({ connector, connection, onChanged }: ConnectionRowProps) {
  const { t } = useTranslation()
  const [editing, setEditing] = useState<'' | 'key' | 'name'>('')
  const [key, setKey] = useState('')
  const [name, setName] = useState(connection.label)
  const [busy, setBusy] = useState<Busy>('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const own = !connection.uses_instance && !connector.fixed_address
  const service = { service: connector.name }
  const keyLabel = connector.key_label || t('connectors.settings.key')
  const id = `connection-${connection.id}`

  const run = async (what: Busy, action: () => Promise<unknown>, done: string) => {
    setBusy(what)
    setError('')
    setNotice('')
    try {
      await action()
      setEditing('')
      setKey('')
      await onChanged()
      setNotice(done)
    } catch (e) {
      setError((e as Error | undefined)?.message || t('common.error'))
    } finally {
      setBusy('')
    }
  }

  const status = connection.problem ? (
    <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center', color: 'var(--danger)' }}>
      <LuTriangleAlert size={14} aria-hidden="true" />
      {t(`connectors.problems.${connection.problem}`, service)}
    </span>
  ) : (
    <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
      <LuCircleCheck size={14} aria-hidden="true" style={{ color: 'var(--success)' }} />
      {connection.account
        ? t('connectors.settings.connectedAs', { account: connection.account })
        : t('connectors.settings.connected')}
    </span>
  )

  return (
    <div style={own ? panelStyle : { display: 'flex', flexDirection: 'column', gap: 10 }}>
      {own && (
        <div>
          <div style={{ fontSize: 14, fontWeight: 500 }}>{serverName(connection)}</div>
          {connection.label && (
            <div style={{ ...hintStyle, marginTop: 2 }}>{hostOf(connection.open_address)}</div>
          )}
        </div>
      )}
      <div role="status" style={{ fontSize: 13, lineHeight: 1.6 }}>
        {status}
        <div style={{ color: 'var(--text-dim)' }}>
          {connection.key_hint
            ? t('connectors.settings.keyEnding', { hint: connection.key_hint })
            : t('connectors.settings.keySaved')}
        </div>
      </div>

      {editing === 'key' && (
        <div>
          <label htmlFor={`${id}-key`} style={labelStyle}>
            {t('connectors.settings.newKey', { label: keyLabel })}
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
          {connection.key_help_url && (
            <a
              href={connection.key_help_url}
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
      )}
      {editing === 'name' && (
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
      )}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {editing === 'key' ? (
          <button
            type="button"
            onClick={() =>
              void run(
                'key',
                () => connectorsApi.updateConnection(connector.id, connection.id, { key }),
                t('connectors.settings.saved', service)
              )
            }
            disabled={Boolean(busy) || !key.trim()}
            style={buttonStyle(true, Boolean(busy) || !key.trim())}
          >
            {busy === 'key' && <Spinner size={13} />}
            {t('connectors.settings.save')}
          </button>
        ) : editing === 'name' ? (
          <button
            type="button"
            onClick={() =>
              void run(
                'name',
                () => connectorsApi.updateConnection(connector.id, connection.id, { label: name }),
                t('connectors.settings.renamed')
              )
            }
            disabled={Boolean(busy)}
            style={buttonStyle(true, Boolean(busy))}
          >
            {busy === 'name' && <Spinner size={13} />}
            {t('connectors.settings.saveName')}
          </button>
        ) : (
          <>
            <button
              type="button"
              onClick={() =>
                void run(
                  'test',
                  () => connectorsApi.testConnection(connector.id, connection.id),
                  t('connectors.settings.works', service)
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
              onClick={() => setEditing('key')}
              disabled={Boolean(busy)}
              style={buttonStyle(false, Boolean(busy))}
            >
              {t('connectors.settings.replace')}
            </button>
            {own && (
              <button
                type="button"
                onClick={() => {
                  setName(connection.label)
                  setEditing('name')
                }}
                disabled={Boolean(busy)}
                style={buttonStyle(false, Boolean(busy))}
              >
                {t('connectors.settings.rename')}
              </button>
            )}
            <button
              type="button"
              onClick={() =>
                void run(
                  'remove',
                  () => connectorsApi.removeConnection(connector.id, connection.id),
                  t('connectors.settings.removed')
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
        {editing && (
          <button
            type="button"
            onClick={() => {
              setEditing('')
              setKey('')
            }}
            disabled={Boolean(busy)}
            style={buttonStyle(false, Boolean(busy))}
          >
            {t('common.cancel')}
          </button>
        )}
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
    </div>
  )
}
