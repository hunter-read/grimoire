import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { LuCircleCheck, LuCircleX, LuSend, LuX } from 'react-icons/lu'
import { campaigns } from '../../api/campaigns'
import { connectors as connectorsApi } from '../../api/connectors'
import type { ConnectorInfo, SendKind, TargetOption } from '../../api/connectors'
import useDialogFocus from '../../hooks/useDialogFocus'
import Spinner from '../Spinner'
import useConnectors from './useConnectors'
import { listDestinations, type Destination } from './destinations'
import { buttonStyle, errorStyle, hintStyle, inputStyle, labelStyle } from './styles'

/** One thing in the campaign that could be sent. */
interface Candidate {
  key: string
  kind: SendKind
  id: string
  name: string
}

type Outcome = { state: 'sent' | 'updated' } | { state: 'failed'; message: string }

const RESOURCE_KINDS: Record<string, SendKind> = { map: 'map', token: 'token', audio: 'audio' }

export interface CampaignSendDialogProps {
  campaignId: string
  campaignName: string
  onClose: () => void
}

/** Every target of `connector`, grouped by label: targets with one label are one choice. */
function targetGroups(connector: ConnectorInfo, kinds: SendKind[]): Map<string, string[]> {
  const groups = new Map<string, string[]>()
  for (const kind of kinds) {
    for (const [name, spec] of Object.entries(connector.sends[kind]?.targets ?? {})) {
      const names = groups.get(spec.label) ?? []
      if (!names.includes(name)) names.push(name)
      groups.set(spec.label, names)
    }
  }
  return groups
}

/**
 * Sends a campaign's maps, tokens, audio and wiki pages to another service in
 * one go, through a connector add-on, each with the connector's default
 * options. Items go one after another, and each says how it went; one that
 * cannot go where you picked (a map to a campaign you only play in) is
 * skipped with the reason rather than stopping the rest.
 */
export default function CampaignSendDialog({
  campaignId,
  campaignName,
  onClose,
}: CampaignSendDialogProps) {
  const { t } = useTranslation()
  const dialogRef = useRef<HTMLDivElement>(null)
  useDialogFocus(dialogRef, { onClose })

  const { connectors } = useConnectors()
  const [candidates, setCandidates] = useState<Candidate[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [destinationKey, setDestinationKey] = useState('')
  const [lists, setLists] = useState<Record<string, TargetOption[] | 'error'>>({})
  const [picked, setPicked] = useState<Record<string, string>>({})
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({})
  const [running, setRunning] = useState(false)

  useEffect(() => {
    let live = true
    Promise.all([campaigns.listResources(campaignId), campaigns.listWikiPages(campaignId)])
      .then(([resources, pages]) => {
        if (!live) return
        const found: Candidate[] = []
        for (const r of resources as {
          resource_type: string
          resource_id: string
          name?: string | null
        }[]) {
          const kind = RESOURCE_KINDS[r.resource_type]
          if (kind) {
            found.push({
              key: `${kind}:${r.resource_id}`,
              kind,
              id: r.resource_id,
              name: r.name || r.resource_id,
            })
          }
        }
        // Only pages the whole campaign can read: a GM's own notes, or a page
        // shared with a few, must not turn up as a handout for everyone.
        for (const p of pages.filter((page) => page.visibility === 'group')) {
          found.push({ key: `handout:${p.id}`, kind: 'handout', id: p.id, name: p.title })
        }
        setCandidates(found)
        setChosen(new Set(found.map((c) => c.key)))
      })
      .catch(() => live && setLoadFailed(true))
    return () => {
      live = false
    }
  }, [campaignId])

  // Servers with a working key; one whose service takes none of this
  // campaign's items still shows, so the dialog can say there is nothing for
  // it rather than nothing set up.
  const usable = useMemo(
    () => listDestinations(connectors ?? []).filter((d) => d.connection && !d.connection.problem),
    [connectors]
  )
  const destination = usable.find((d) => d.key === destinationKey) ?? usable[0] ?? null
  const connector = destination?.connector ?? null
  const destinationName = (d: Destination) =>
    d.server === null
      ? d.connector.name
      : t('connectors.send.destinationName', {
          service: d.connector.name,
          server: d.server || t('connectors.send.serverOwn'),
        })
  const sendable = useMemo(
    () => (candidates ?? []).filter((c) => connector && c.kind in connector.sends),
    [candidates, connector]
  )
  const kinds = useMemo(() => [...new Set(sendable.map((c) => c.kind))], [sendable])
  const groups = useMemo(
    () => (connector ? targetGroups(connector, kinds) : new Map<string, string[]>()),
    [connector, kinds]
  )

  // Ask the service for every target the chosen items need.
  useEffect(() => {
    if (!destination) return undefined
    let live = true
    setLists({})
    setPicked({})
    const names = [...new Set([...groups.values()].flat())]
    for (const name of names) {
      connectorsApi
        .targets(destination.connector.id, name, destination.connection?.id)
        .then((res) => live && setLists((prev) => ({ ...prev, [name]: res.items })))
        .catch(() => live && setLists((prev) => ({ ...prev, [name]: 'error' })))
    }
    return () => {
      live = false
    }
  }, [destination, groups])

  /** The choices for one label: every target with it, merged by id. */
  const choicesFor = (names: string[]): TargetOption[] | null => {
    const merged = new Map<string, TargetOption>()
    for (const name of names) {
      const list = lists[name]
      if (list === undefined) return null
      if (list !== 'error') list.forEach((item) => merged.set(item.id, item))
    }
    return [...merged.values()]
  }

  /** The targets for one item, or why it cannot go. */
  const targetsFor = (item: Candidate): Record<string, string> | string => {
    const spec = connector?.sends[item.kind]
    const out: Record<string, string> = {}
    for (const [name, target] of Object.entries(spec?.targets ?? {})) {
      const id = picked[target.label] ?? ''
      const list = lists[name]
      const fits = Boolean(id) && Array.isArray(list) && list.some((x) => x.id === id)
      if (fits) out[name] = id
      else if (target.required) return t('connectors.bulk.cannotGo', { label: target.label })
    }
    return out
  }

  const run = async () => {
    if (!connector) return
    setRunning(true)
    setOutcomes({})
    for (const item of sendable.filter((c) => chosen.has(c.key))) {
      const targets = targetsFor(item)
      if (typeof targets === 'string') {
        setOutcomes((prev) => ({ ...prev, [item.key]: { state: 'failed', message: targets } }))
        continue
      }
      try {
        const res = await connectorsApi.send(
          { kind: item.kind, id: item.id, campaignId },
          connector.id,
          { targets, options: {}, connection_id: destination?.connection?.id ?? null }
        )
        setOutcomes((prev) => ({
          ...prev,
          [item.key]: { state: res.updated ? 'updated' : 'sent' },
        }))
      } catch (e) {
        const message = (e as Error | undefined)?.message || t('common.error')
        setOutcomes((prev) => ({ ...prev, [item.key]: { state: 'failed', message } }))
      }
    }
    setRunning(false)
  }

  const toggle = (key: string) =>
    setChosen((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })

  const outcomeIcon = (key: string) => {
    const o = outcomes[key]
    if (!o) return null
    if (o.state === 'failed') {
      return (
        <span
          style={{
            ...errorStyle,
            marginTop: 0,
            display: 'inline-flex',
            gap: 4,
            alignItems: 'center',
          }}
        >
          <LuCircleX size={13} aria-hidden="true" /> {o.message}
        </span>
      )
    }
    return (
      <span
        style={{
          display: 'inline-flex',
          gap: 4,
          alignItems: 'center',
          color: 'var(--success)',
          fontSize: 12,
        }}
      >
        <LuCircleCheck size={13} aria-hidden="true" />
        {t(o.state === 'updated' ? 'connectors.bulk.updated' : 'connectors.bulk.sent')}
      </span>
    )
  }

  const body = () => {
    if (loadFailed) {
      return (
        <p role="alert" style={errorStyle}>
          {t('connectors.bulk.loadFailed')}
        </p>
      )
    }
    if (connectors === null || candidates === null) return <Spinner size={16} />
    if (!connector) {
      return (
        <div>
          <p style={{ fontSize: 13, lineHeight: 1.5 }}>{t('connectors.bulk.noConnection')}</p>
          <Link to="/settings/connections#connectors" onClick={onClose} style={buttonStyle(true)}>
            {t('connectors.send.openSettings')}
          </Link>
        </div>
      )
    }
    const done = Object.keys(outcomes).length
    const count = sendable.filter((c) => chosen.has(c.key)).length
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {usable.length > 1 && destination && (
          <div>
            <label htmlFor="bulk-connector" style={labelStyle}>
              {t('connectors.send.destination')}
            </label>
            <select
              id="bulk-connector"
              value={destination.key}
              onChange={(e) => setDestinationKey(e.target.value)}
              style={inputStyle}
              disabled={running}
            >
              {usable.map((d) => (
                <option key={d.key} value={d.key}>
                  {destinationName(d)}
                </option>
              ))}
            </select>
          </div>
        )}
        {[...groups.entries()].map(([label, names]) => {
          const choices = choicesFor(names)
          const id = `bulk-target-${names.join('-')}`
          return (
            <div key={label}>
              <label htmlFor={id} style={labelStyle}>
                {label}
              </label>
              {choices === null ? (
                <Spinner size={14} />
              ) : (
                <select
                  id={id}
                  value={picked[label] ?? ''}
                  onChange={(e) => setPicked((prev) => ({ ...prev, [label]: e.target.value }))}
                  style={inputStyle}
                  disabled={running}
                >
                  <option value="">{t('connectors.send.noTarget')}</option>
                  {choices.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.detail ? `${item.name} (${item.detail})` : item.name}
                    </option>
                  ))}
                </select>
              )}
            </div>
          )
        })}
        {sendable.length === 0 ? (
          <p style={hintStyle}>{t('connectors.bulk.nothing', { service: connector.name })}</p>
        ) : (
          <fieldset style={{ border: 'none', padding: 0, margin: 0 }}>
            <legend style={labelStyle}>{t('connectors.bulk.items')}</legend>
            <ul
              style={{
                listStyle: 'none',
                margin: 0,
                padding: 0,
                maxHeight: 280,
                overflowY: 'auto',
              }}
            >
              {sendable.map((item) => (
                <li key={item.key} style={{ padding: '4px 0', fontSize: 13 }}>
                  <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <input
                      type="checkbox"
                      checked={chosen.has(item.key)}
                      onChange={() => toggle(item.key)}
                      disabled={running}
                    />
                    <span style={{ color: 'var(--text-dim)', minWidth: 64 }}>
                      {t(`connectors.kinds.${item.kind}`)}
                    </span>
                    <span style={{ overflowWrap: 'anywhere' }}>{item.name}</span>
                  </label>
                  <div style={{ paddingLeft: 24 }}>{outcomeIcon(item.key)}</div>
                </li>
              ))}
            </ul>
          </fieldset>
        )}
        <p style={hintStyle}>{t('connectors.bulk.defaults')}</p>
        {kinds.includes('handout') && <p style={hintStyle}>{t('connectors.bulk.pages')}</p>}
        {done > 0 && !running && (
          <p role="status" style={hintStyle}>
            {t('connectors.bulk.summary', {
              sent: Object.values(outcomes).filter((o) => o.state !== 'failed').length,
              failed: Object.values(outcomes).filter((o) => o.state === 'failed').length,
            })}
          </p>
        )}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button type="button" onClick={onClose} style={buttonStyle(false)}>
            {t('common.close')}
          </button>
          <button
            type="button"
            onClick={() => void run()}
            disabled={running || count === 0}
            style={buttonStyle(true, running || count === 0)}
          >
            {running ? <Spinner size={13} /> : <LuSend size={13} aria-hidden="true" />}
            {running
              ? t('connectors.bulk.progress', { done, total: count })
              : t('connectors.bulk.submit', { count, service: connector.name })}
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
      aria-labelledby="bulk-send-title"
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
        if (e.target === e.currentTarget && !running) onClose()
      }}
    >
      <div
        style={{
          background: 'var(--bg-panel)',
          border: '1px solid var(--border)',
          borderRadius: 10,
          padding: 24,
          width: 520,
          maxWidth: '92vw',
          maxHeight: '90vh',
          overflowY: 'auto',
          boxSizing: 'border-box',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h2
            id="bulk-send-title"
            style={{
              margin: 0,
              fontFamily: 'inherit',
              letterSpacing: 'normal',
              color: 'var(--text)',
              fontSize: 15,
              fontWeight: 600,
            }}
          >
            {t('connectors.bulk.title')}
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
        <p style={{ fontSize: 13, color: 'var(--text-muted)', margin: '4px 0 16px' }}>
          {campaignName}
        </p>
        {body()}
      </div>
    </div>
  )
}
