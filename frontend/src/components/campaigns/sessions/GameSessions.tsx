import { useEffect, useState, type CSSProperties } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuClipboardCheck, LuCompass, LuPlus } from 'react-icons/lu'
import { campaigns, type Schema } from '../../../api'
import useAsyncAction from '../../../hooks/useAsyncAction'
import LoadError from '../../LoadError'
import Spinner from '../../Spinner'
import SegmentControl from '../SegmentControl'
import PeopleDialog from './PeopleDialog'
import SessionForm from './SessionForm'
import SessionItem, { type SessionAction } from './SessionItem'
import useGameSessions, { type SessionsTab } from './useGameSessions'
import type { GameSession } from './sessionWhen'
import { goldBtn, quietBtn } from './sessionStyles'

export interface GameSessionsProps {
  campaign: Schema<'CampaignOut'>
  viewerId?: string
  canTakePart: boolean
  canManage: boolean
  style?: CSSProperties
}

type Dialog =
  | { kind: 'form'; session?: GameSession; scheduling?: boolean }
  | { kind: 'people'; mode: 'players' | 'attendance'; session?: GameSession }

/**
 * A campaign's single sessions. Anybody at the table proposes one and signs up;
 * a GM schedules it, and afterwards writes down who came. Beside the regular
 * schedule, not instead of it: an open table may have no regular one at all.
 */
export default function GameSessions({
  campaign,
  viewerId,
  canTakePart,
  canManage,
  style,
}: GameSessionsProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [tab, setTab] = useState<SessionsTab>('open')
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const { sessions, total, failed, reload, loadMore } = useGameSessions(campaign.id, tab)
  const { run, busy, error } = useAsyncAction()
  const notes = useNoteTitles(campaign.id, !!sessions?.some((s) => s.details.includes('[[')))

  const change = (action: () => Promise<unknown>) =>
    void run(async () => {
      await action()
      await reload()
    })
  const patch = (session: GameSession, status: 'proposed' | 'scheduled' | 'cancelled') =>
    change(() => campaigns.updateGameSession(campaign.id, session.id, { status }))

  const onAction = (action: SessionAction, session: GameSession) => {
    const { id, title } = session
    switch (action) {
      case 'join':
        return change(() => campaigns.joinGameSession(campaign.id, id, viewerId ?? ''))
      case 'leave':
        return change(() => campaigns.leaveGameSession(campaign.id, id, viewerId ?? ''))
      case 'edit':
        return setDialog({ kind: 'form', session })
      case 'schedule':
        return setDialog({ kind: 'form', session, scheduling: true })
      case 'players':
      case 'attendance':
        return setDialog({ kind: 'people', mode: action, session })
      case 'unschedule':
        return patch(session, 'proposed')
      case 'reopen':
        // With its date it is on again; without one it was only a proposal.
        return patch(session, session.session_date ? 'scheduled' : 'proposed')
      case 'callOff':
        if (confirm(t('gameSessions.callOffConfirm', { title }))) patch(session, 'cancelled')
        return
      case 'remove':
        if (confirm(t('gameSessions.removeConfirm', { title })))
          change(() => campaigns.deleteGameSession(campaign.id, id))
        return
      case 'report':
        return void run(async () => {
          const { page_id } = await campaigns.startSessionReport(campaign.id, id)
          await navigate(`/campaigns/${campaign.id}/notes?note=${encodeURIComponent(page_id)}`, {
            state: { editNote: page_id },
          })
        })
    }
  }

  return (
    <section aria-label={t('gameSessions.title')} style={style}>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 10,
          marginBottom: 14,
        }}
      >
        <h2
          style={{ fontSize: 15, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}
        >
          <LuCompass size={15} aria-hidden="true" /> {t('gameSessions.title')}
        </h2>
        {canTakePart && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {canManage && (
              <button
                type="button"
                onClick={() => setDialog({ kind: 'people', mode: 'attendance' })}
                style={quietBtn}
              >
                <LuClipboardCheck size={14} aria-hidden="true" /> {t('gameSessions.record')}
              </button>
            )}
            <button type="button" onClick={() => setDialog({ kind: 'form' })} style={goldBtn}>
              <LuPlus size={14} aria-hidden="true" /> {t('gameSessions.propose')}
            </button>
          </div>
        )}
      </div>

      <div style={{ maxWidth: 280, marginBottom: 12 }}>
        <SegmentControl
          value={tab}
          options={[
            { key: 'open', label: t('gameSessions.ahead') },
            { key: 'past', label: t('gameSessions.past') },
          ]}
          onChange={setTab}
          label={t('gameSessions.title')}
        />
      </div>

      {error && (
        <p role="alert" style={{ color: 'var(--danger)', fontSize: 13, margin: '0 0 10px' }}>
          {error}
        </p>
      )}

      {sessions ? (
        <>
          {sessions.length === 0 && (
            <p style={{ fontSize: 14, color: 'var(--text-muted)', margin: 0 }}>
              {t(tab === 'open' ? 'gameSessions.emptyAhead' : 'gameSessions.emptyPast')}
            </p>
          )}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, 340px), 1fr))',
              gap: 12,
              alignItems: 'start',
            }}
          >
            {sessions.map((session) => (
              <SessionItem
                key={session.id}
                session={session}
                campaignId={campaign.id}
                viewerId={viewerId}
                canTakePart={canTakePart}
                canManage={canManage}
                busy={busy}
                notes={notes}
                onAction={onAction}
              />
            ))}
          </div>
          {sessions.length < total && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void run(loadMore)}
              style={{ ...quietBtn, marginTop: 12 }}
            >
              {t('gameSessions.showOlder')}
            </button>
          )}
        </>
      ) : failed ? (
        <LoadError onRetry={() => void reload()} />
      ) : (
        <Spinner size={18} />
      )}

      {dialog?.kind === 'form' && (
        <SessionForm
          campaign={campaign}
          viewerId={viewerId}
          canManage={canManage}
          session={dialog.session}
          scheduling={dialog.scheduling}
          onClose={() => setDialog(null)}
          onSaved={() => void reload()}
        />
      )}
      {dialog?.kind === 'people' && (
        <PeopleDialog
          campaign={campaign}
          viewerId={viewerId}
          mode={dialog.mode}
          session={dialog.session}
          onClose={() => setDialog(null)}
          onSaved={() => {
            // Something just recorded is with the past ones.
            if (dialog.mode === 'attendance' && tab === 'open') setTab('past')
            else void reload()
          }}
        />
      )}
    </section>
  )
}

/** The notes a [[link]] can lead to, asked for only once there is a link. */
function useNoteTitles(campaignId: string, wanted: boolean): Schema<'WikiPageTitleOut'>[] {
  const [titles, setTitles] = useState<Schema<'WikiPageTitleOut'>[]>([])
  useEffect(() => {
    if (!wanted) return
    let cancelled = false
    campaigns
      .wikiTitles(campaignId)
      .then((rows) => {
        if (!cancelled) setTitles(rows)
      })
      .catch(() => {
        // The links stay plain text.
      })
    return () => {
      cancelled = true
    }
  }, [campaignId, wanted])
  return titles
}
