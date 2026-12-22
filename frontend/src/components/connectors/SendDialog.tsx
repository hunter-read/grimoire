import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { LuCircleCheck, LuExternalLink, LuSend, LuX } from 'react-icons/lu'
import { connectors as connectorsApi } from '../../api/connectors'
import type { Schema } from '../../api/client'
import type { SendSubject, SentRecord, TargetOption } from '../../api/connectors'
import useDialogFocus from '../../hooks/useDialogFocus'
import Spinner from '../Spinner'
import useConnectors from './useConnectors'
import { listDestinations, type Destination } from './destinations'
import { buttonStyle, errorStyle, hintStyle, inputStyle, labelStyle } from './styles'

type OptionValue = string | number | boolean | null
type OptionDef = Schema<'ConnectorOption'>

export interface SendDialogProps {
  subject: SendSubject
  /** What is being sent, shown under the title. */
  title: string
  /** The connector to start on, when the menu named one: its server's own, or first. */
  connectorId?: string
  /** A caution shown above the send button, such as for a private page. */
  notice?: string
  onClose: () => void
}

/** Where a connection needs fixing, or null when it can send. */
function connectionProblem(destination: Destination): string | null {
  if (!destination.connection) return 'notConnected'
  return destination.connection.problem ?? null
}

function initialOptions(defs: Record<string, OptionDef>): Record<string, OptionValue> {
  // A select with no default starts on its first choice, as the list shows it.
  return Object.fromEntries(
    Object.entries(defs).map(([k, d]) => [
      k,
      d.default ?? (d.type === 'select' ? (d.choices?.[0]?.value ?? null) : null),
    ])
  )
}

/**
 * Sends one item - a map, token, track, handout or character - to another
 * service through a connector add-on, with the user's own saved key.
 *
 * Asks the service what can be sent into (a campaign there), offers the
 * options the add-on declares, and says when the item went to the same place
 * before: sending again then updates that copy, if the add-on supports it.
 */
export default function SendDialog({
  subject,
  title,
  connectorId,
  notice,
  onClose,
}: SendDialogProps) {
  const { t, i18n } = useTranslation()
  const dialogRef = useRef<HTMLDivElement>(null)
  useDialogFocus(dialogRef, { onClose })

  const { connectors } = useConnectors()
  const usable = useMemo(
    () => (connectors ?? []).filter((c) => subject.kind in c.sends),
    [connectors, subject.kind]
  )
  const destinations = useMemo(() => listDestinations(usable), [usable])
  const [chosenKey, setChosenKey] = useState('')
  const destination =
    destinations.find((d) => d.key === chosenKey) ??
    destinations.find((d) => d.connector.id === connectorId) ??
    destinations[0] ??
    null
  const connector = destination?.connector ?? null
  const connection = destination?.connection ?? null
  const send = connector ? connector.sends[subject.kind] : null
  const problem = destination ? connectionProblem(destination) : null
  const destinationName = (d: Destination) =>
    d.server === null
      ? d.connector.name
      : t('connectors.send.destinationName', {
          service: d.connector.name,
          server: d.server || t('connectors.send.serverOwn'),
        })

  const optionDefs: Record<string, OptionDef> = send?.options ?? {}
  const [options, setOptions] = useState<Record<string, OptionValue>>({})
  const [targets, setTargets] = useState<Record<string, string>>({})
  const [choices, setChoices] = useState<Record<string, TargetOption[] | 'error'>>({})
  const [sent, setSent] = useState<SentRecord[]>([])
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<{ updated: boolean; link?: string | null } | null>(null)

  const targetNames = useMemo(() => Object.keys(send?.targets ?? {}), [send])

  // A different destination starts from its own defaults and targets.
  useEffect(() => {
    if (!destination || !send) return undefined
    setOptions(initialOptions(send.options ?? {}))
    setTargets({})
    setChoices({})
    setResult(null)
    setError('')
    if (problem) return undefined
    let live = true
    for (const name of targetNames) {
      connectorsApi
        .targets(destination.connector.id, name, destination.connection?.id)
        .then((res) => {
          if (!live) return
          setChoices((prev) => ({ ...prev, [name]: res.items }))
          // A required target starts on the first choice; an optional one on none.
          if (send.targets[name]?.required && res.items[0]) {
            setTargets((prev) => ({ ...prev, [name]: prev[name] ?? res.items[0].id }))
          }
        })
        .catch(() => live && setChoices((prev) => ({ ...prev, [name]: 'error' })))
    }
    return () => {
      live = false
    }
  }, [destination, send, problem, targetNames])

  useEffect(() => {
    let live = true
    connectorsApi
      .sent(subject.kind, subject.id)
      .then((res) => live && setSent(res.sends))
      .catch(() => live && setSent([]))
    return () => {
      live = false
    }
  }, [subject.kind, subject.id, result])

  const before = connector
    ? sent.find(
        (s) =>
          s.connector_id === connector.id &&
          // The server matches the address too: a send to another address is
          // a fresh copy there.
          s.address === connection?.address &&
          targetNames.every((name) => (s.targets[name] ?? '') === (targets[name] ?? ''))
      )
    : undefined

  const missingTarget = targetNames.some((name) => send?.targets[name]?.required && !targets[name])

  const submit = async () => {
    if (!connector) return
    setSending(true)
    setError('')
    try {
      const picked = Object.fromEntries(Object.entries(targets).filter(([, v]) => v))
      const chosen = Object.fromEntries(Object.entries(options).filter(([, v]) => v !== null))
      const res = await connectorsApi.send(subject, connector.id, {
        targets: picked,
        options: chosen,
        connection_id: connection?.id ?? null,
      })
      setResult({ updated: res.updated, link: res.link })
    } catch (e) {
      setError((e as Error | undefined)?.message || t('common.error'))
    } finally {
      setSending(false)
    }
  }

  const renderOption = (name: string, def: OptionDef) => {
    const id = `send-option-${name}`
    const value = options[name]
    if (def.type === 'boolean') {
      return (
        <label key={name} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
          <input
            id={id}
            type="checkbox"
            checked={Boolean(value)}
            onChange={(e) => setOptions((prev) => ({ ...prev, [name]: e.target.checked }))}
          />
          {def.label}
        </label>
      )
    }
    return (
      <div key={name}>
        <label htmlFor={id} style={labelStyle}>
          {def.label}
        </label>
        {def.type === 'select' ? (
          <select
            id={id}
            value={String(value ?? '')}
            onChange={(e) => {
              const choice = def.choices?.find((c) => String(c.value) === e.target.value)
              setOptions((prev) => ({ ...prev, [name]: choice ? choice.value : null }))
            }}
            style={inputStyle}
          >
            {def.choices?.map((c) => (
              <option key={String(c.value)} value={String(c.value)}>
                {c.label}
              </option>
            ))}
          </select>
        ) : (
          <input
            id={id}
            type={def.type === 'number' ? 'number' : 'text'}
            min={def.min ?? undefined}
            max={def.max ?? undefined}
            value={value === null || value === undefined ? '' : String(value)}
            onChange={(e) => {
              const raw = e.target.value
              const next = def.type === 'number' ? (raw === '' ? null : Number(raw)) : raw
              setOptions((prev) => ({ ...prev, [name]: next }))
            }}
            style={def.type === 'number' ? { ...inputStyle, width: 120 } : inputStyle}
          />
        )}
        {def.help && <p style={hintStyle}>{def.help}</p>}
      </div>
    )
  }

  const renderTarget = (name: string) => {
    const spec = send?.targets[name]
    const list = choices[name]
    const id = `send-target-${name}`
    return (
      <div key={name}>
        <label htmlFor={id} style={labelStyle}>
          {spec?.label}
        </label>
        {list === undefined ? (
          <Spinner size={14} />
        ) : list === 'error' ? (
          <p role="alert" style={errorStyle}>
            {t('connectors.send.targetsFailed', { service: connector?.name })}
          </p>
        ) : list.length === 0 && spec?.required ? (
          <p style={hintStyle}>{t('connectors.send.noTargets', { service: connector?.name })}</p>
        ) : (
          <select
            id={id}
            value={targets[name] ?? ''}
            onChange={(e) => setTargets((prev) => ({ ...prev, [name]: e.target.value }))}
            style={inputStyle}
          >
            {!spec?.required && <option value="">{t('connectors.send.noTarget')}</option>}
            {list.map((item) => (
              <option key={item.id} value={item.id}>
                {item.detail ? `${item.name} (${item.detail})` : item.name}
              </option>
            ))}
          </select>
        )}
      </div>
    )
  }

  const body = () => {
    if (connectors === null) return <Spinner size={16} />
    if (!connector) return <p style={hintStyle}>{t('connectors.send.noneInstalled')}</p>
    if (problem) {
      return (
        <div>
          <p style={{ fontSize: 13, lineHeight: 1.5 }}>
            {t(`connectors.problems.${problem}`, { service: connector.name })}
          </p>
          <Link to="/settings/connections#connectors" onClick={onClose} style={buttonStyle(true)}>
            {t('connectors.send.openSettings')}
          </Link>
        </div>
      )
    }
    if (result) {
      return (
        <div role="status">
          <p style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 14 }}>
            <LuCircleCheck size={16} aria-hidden="true" style={{ color: 'var(--success)' }} />
            {t(result.updated ? 'connectors.send.updated' : 'connectors.send.sent', {
              service: connector.name,
            })}
          </p>
          <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
            {result.link && (
              <a
                href={result.link}
                target="_blank"
                rel="noopener noreferrer"
                style={buttonStyle(true)}
              >
                <LuExternalLink size={13} aria-hidden="true" />
                {t('connectors.send.open', { service: connector.name })}
              </a>
            )}
            <button type="button" onClick={onClose} style={buttonStyle(false)}>
              {t('common.close')}
            </button>
          </div>
        </div>
      )
    }
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {destinations.length > 1 && destination && (
          <div>
            <label htmlFor="send-connector" style={labelStyle}>
              {t('connectors.send.destination')}
            </label>
            <select
              id="send-connector"
              value={destination.key}
              onChange={(e) => setChosenKey(e.target.value)}
              style={inputStyle}
            >
              {destinations.map((d) => (
                <option key={d.key} value={d.key}>
                  {destinationName(d)}
                </option>
              ))}
            </select>
          </div>
        )}
        {targetNames.map(renderTarget)}
        {Object.entries(optionDefs).map(([name, def]) => renderOption(name, def))}
        {before && (
          <p style={hintStyle} data-testid="send-before">
            {t(before.updates ? 'connectors.send.beforeUpdates' : 'connectors.send.beforeCopies', {
              when: before.sent_at
                ? new Date(before.sent_at).toLocaleDateString(i18n.language)
                : '',
            })}
          </p>
        )}
        {notice && (
          <p
            data-testid="send-notice"
            style={{ ...hintStyle, color: 'var(--warning)', fontWeight: 500 }}
          >
            {notice}
          </p>
        )}
        {error && (
          <p role="alert" style={errorStyle}>
            {error}
          </p>
        )}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" onClick={onClose} style={buttonStyle(false)}>
            {t('common.cancel')}
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={sending || missingTarget}
            style={buttonStyle(true, sending || missingTarget)}
          >
            {sending ? <Spinner size={13} /> : <LuSend size={13} aria-hidden="true" />}
            {sending
              ? t('connectors.send.sending')
              : t('connectors.send.submit', { service: connector.name })}
          </button>
        </div>
      </div>
    )
  }

  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby="send-dialog-title"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 1200,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'var(--scrim)',
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        style={{
          background: 'var(--bg-panel)',
          border: '1px solid var(--border)',
          borderRadius: 10,
          padding: 24,
          width: 440,
          maxWidth: '92vw',
          maxHeight: '90vh',
          overflowY: 'auto',
          boxSizing: 'border-box',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h2
            id="send-dialog-title"
            style={{
              margin: 0,
              fontFamily: 'inherit',
              letterSpacing: 'normal',
              color: 'var(--text)',
              fontSize: 15,
              fontWeight: 600,
            }}
          >
            {connector
              ? t('connectors.send.title', { service: connector.name })
              : t('connectors.send.titleAny')}
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('common.close')}
            style={{
              background: 'none',
              border: 'none',
              cursor: 'pointer',
              color: 'var(--text-muted)',
              display: 'flex',
              padding: 2,
            }}
          >
            <LuX size={16} />
          </button>
        </div>
        <p
          style={{
            fontSize: 13,
            color: 'var(--text-muted)',
            margin: '4px 0 16px',
            overflowWrap: 'anywhere',
          }}
        >
          {title}
        </p>
        {body()}
      </div>
    </div>
  )
}
