import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuX, LuHistory, LuRotateCcw } from 'react-icons/lu'
import { campaigns, type Schema } from '../../../api'
import useDialogFocus from '../../../hooks/useDialogFocus'
import useIsMobile from '../../../hooks/useIsMobile'
import { formatDateTime, parseUtc } from '../../../utils/relativeTime'
import { backdrop, panel, closeBtn, chip, emptyText, goldBtn } from '../wikiTemplateStyles'
import { diffLines } from './lineDiff'

type History = Schema<'WikiHistoryOut'>
type Revision = Schema<'WikiRevisionOut'>

interface WikiHistoryModalProps {
  campaignId: string
  /** The page as the viewer reads it now, to compare a version against. */
  page: { id: string; title: string; body?: string | null }
  /** Called once a version has been restored, to reload the page. */
  onRestored: () => void
  onClose: () => void
}

type View = 'changes' | 'text'

const textBox: CSSProperties = {
  margin: 0,
  padding: 12,
  background: 'var(--bg-deep)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  fontFamily: 'monospace',
  fontSize: 12,
  lineHeight: 1.6,
  whiteSpace: 'pre-wrap',
  overflowWrap: 'anywhere',
}

const lineStyle = (kind: 'same' | 'add' | 'remove'): CSSProperties => ({
  display: 'block',
  minHeight: '1.6em',
  paddingLeft: 6,
  borderLeft: `3px solid ${
    kind === 'add' ? 'var(--success)' : kind === 'remove' ? 'var(--danger)' : 'transparent'
  }`,
  background:
    kind === 'add'
      ? 'color-mix(in srgb, var(--success) 14%, transparent)'
      : kind === 'remove'
        ? 'color-mix(in srgb, var(--danger) 14%, transparent)'
        : undefined,
  color: kind === 'same' ? 'var(--text-dim)' : 'var(--text)',
})

/**
 * A wiki page's history (issue #1090): its versions, newest first, each with
 * who saved it and when. Picking one shows what changed between it and the
 * page as it is now - or its whole text - and, for someone who may edit the
 * page, restores it. Restoring is a save of its own, so it can be undone here
 * in turn.
 */
export default function WikiHistoryModal({
  campaignId,
  page,
  onRestored,
  onClose,
}: WikiHistoryModalProps) {
  const { t, i18n } = useTranslation()
  const isMobile = useIsMobile()
  const dialogRef = useRef<HTMLDivElement>(null)
  useDialogFocus(dialogRef, { onClose })
  const [history, setHistory] = useState<History | null>(null)
  const [failed, setFailed] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [revision, setRevision] = useState<Revision | null>(null)
  // One version failing to load leaves the list to pick another from.
  const [revisionFailed, setRevisionFailed] = useState(false)
  const [view, setView] = useState<View>('changes')
  const [restoring, setRestoring] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let ignore = false
    campaigns
      .wikiHistory(campaignId, page.id)
      .then((loaded) => {
        if (ignore) return
        setHistory(loaded)
        // Open on the newest earlier version: the current one has nothing to
        // compare against.
        const first = loaded.revisions.find((r) => !r.is_current) ?? loaded.revisions[0]
        setSelectedId(first?.id ?? null)
      })
      .catch(() => {
        if (!ignore) setFailed(true)
      })
    return () => {
      ignore = true
    }
  }, [campaignId, page.id])

  useEffect(() => {
    if (!selectedId) return
    let ignore = false
    setRevision(null)
    setRevisionFailed(false)
    campaigns
      .wikiRevision(campaignId, page.id, selectedId)
      .then((loaded) => {
        if (!ignore) setRevision(loaded)
      })
      .catch(() => {
        if (!ignore) setRevisionFailed(true)
      })
    return () => {
      ignore = true
    }
  }, [campaignId, page.id, selectedId])

  const when = (iso: string | null | undefined) => {
    const date = parseUtc(iso)
    return date ? formatDateTime(date, i18n.language) : ''
  }
  const selected = history?.revisions.find((r) => r.id === selectedId) ?? null

  const restore = async () => {
    if (
      !selected ||
      !confirm(t('wiki.history.restoreConfirm', { date: when(selected.updated_at) }))
    )
      return
    setRestoring(true)
    setError('')
    try {
      await campaigns.restoreWikiRevision(campaignId, page.id, selected.id)
    } catch (e) {
      setError((e as Error).message)
      setRestoring(false)
      return
    }
    onRestored()
    onClose()
  }

  const diff = revision && view === 'changes' ? diffLines(revision.body, page.body ?? '') : null

  const detail = revisionFailed ? (
    <p style={emptyText}>{t('wiki.history.versionFailed')}</p>
  ) : !revision ? (
    <p style={emptyText}>{t('common.loading')}</p>
  ) : (
    <>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          flexWrap: 'wrap',
          marginBottom: 10,
        }}
      >
        <button
          type="button"
          style={chip(view === 'changes')}
          aria-pressed={view === 'changes'}
          onClick={() => setView('changes')}
        >
          {t('wiki.history.changes')}
        </button>
        <button
          type="button"
          style={chip(view === 'text')}
          aria-pressed={view === 'text'}
          onClick={() => setView('text')}
        >
          {t('wiki.history.text')}
        </button>
        <span style={{ flex: 1 }} />
        {history?.can_restore && selected && !selected.is_current && (
          <button
            type="button"
            style={{ ...goldBtn, opacity: restoring ? 0.6 : 1 }}
            disabled={restoring}
            onClick={() => void restore()}
          >
            <LuRotateCcw size={13} /> {t('wiki.history.restore')}
          </button>
        )}
      </div>
      {revision.title !== page.title && (
        <p style={{ fontSize: 13, margin: '0 0 8px' }}>
          {t('wiki.history.titleWas', { title: revision.title })}
        </p>
      )}
      {error && (
        <p role="alert" style={{ color: 'var(--danger)', fontSize: 13, margin: '0 0 8px' }}>
          {error}
        </p>
      )}
      {view === 'text' ? (
        <pre style={textBox}>{revision.body || t('wiki.history.empty')}</pre>
      ) : selected?.is_current || revision.body === (page.body ?? '') ? (
        <p style={emptyText}>{t('wiki.history.noChanges')}</p>
      ) : diff ? (
        <>
          <p style={{ ...emptyText, paddingTop: 0 }}>{t('wiki.history.changesHint')}</p>
          <pre style={textBox} data-testid="wiki-history-diff">
            {diff.map((line, i) => (
              <span key={i} data-kind={line.kind} style={lineStyle(line.kind)}>
                {line.kind === 'add' ? '+ ' : line.kind === 'remove' ? '− ' : '  '}
                {line.text}
              </span>
            ))}
          </pre>
        </>
      ) : (
        <p style={emptyText}>{t('wiki.history.tooLarge')}</p>
      )}
    </>
  )

  return (
    <div style={backdrop} onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="wiki-history-title"
        style={{ ...panel, maxWidth: 900, height: '85vh' }}
      >
        <button onClick={onClose} aria-label={t('common.close')} style={closeBtn}>
          <LuX size={18} />
        </button>
        <h2
          id="wiki-history-title"
          style={{
            fontSize: 16,
            fontWeight: 600,
            margin: '0 32px 14px 0',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <LuHistory size={16} /> {t('wiki.history.title', { title: page.title })}
        </h2>
        {failed ? (
          <p style={emptyText}>{t('wiki.history.loadFailed')}</p>
        ) : !history ? (
          <p style={emptyText}>{t('common.loading')}</p>
        ) : history.revisions.length === 0 ? (
          <p style={emptyText}>{t('wiki.history.none')}</p>
        ) : (
          <div
            style={{
              display: 'flex',
              flexDirection: isMobile ? 'column' : 'row',
              gap: 16,
              minHeight: 0,
              flex: 1,
            }}
          >
            <ul
              aria-label={t('wiki.history.versions')}
              style={{
                listStyle: 'none',
                margin: 0,
                padding: 0,
                flex: isMobile ? '0 0 auto' : '0 0 220px',
                maxHeight: isMobile ? 180 : undefined,
                overflowY: 'auto',
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
              }}
            >
              {history.revisions.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    aria-current={r.id === selectedId ? 'true' : undefined}
                    onClick={() => setSelectedId(r.id)}
                    style={{
                      width: '100%',
                      textAlign: 'left',
                      padding: '8px 10px',
                      borderRadius: 8,
                      border: `1px solid ${r.id === selectedId ? 'var(--gold)' : 'var(--border)'}`,
                      background: r.id === selectedId ? 'var(--bg-card)' : 'transparent',
                      color: 'var(--text)',
                      cursor: 'pointer',
                      font: 'inherit',
                    }}
                  >
                    <span style={{ display: 'block', fontSize: 13 }}>{when(r.updated_at)}</span>
                    <span style={{ display: 'block', fontSize: 12, color: 'var(--text-muted)' }}>
                      {r.edited_by_name || t('wiki.history.unknownEditor')}
                      {r.is_current && ` · ${t('wiki.history.current')}`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <div style={{ flex: 1, minWidth: 0, minHeight: 0, overflowY: 'auto' }}>{detail}</div>
          </div>
        )}
      </div>
    </div>
  )
}
