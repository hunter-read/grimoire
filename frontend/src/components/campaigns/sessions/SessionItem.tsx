import { Link, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  LuBan,
  LuCalendarCheck,
  LuNotebookPen,
  LuPencil,
  LuTrash2,
  LuUndo2,
  LuUserCheck,
  LuUsers,
} from 'react-icons/lu'
import type { Schema } from '../../../api'
import WikiMarkdown from '../WikiMarkdown'
import PeopleNames from './PeopleNames'
import PlayedPeople from './PlayedPeople'
import SessionMenu, { type SessionMenuItem } from './SessionMenu'
import { formatWhen, isOverdue, type GameSession } from './sessionWhen'
import { goldBtn, linkBtn, quietBtn } from './sessionStyles'

/** What a session's buttons and menu ask for. */
export type SessionAction =
  | 'join'
  | 'leave'
  | 'edit'
  | 'schedule'
  | 'players'
  | 'attendance'
  | 'unschedule'
  | 'reopen'
  | 'callOff'
  | 'remove'
  | 'report'

export interface SessionItemProps {
  session: GameSession
  campaignId: string
  viewerId?: string
  /** Whether the viewer is at the table, and it can be changed now. */
  canTakePart: boolean
  /** Whether they also run the campaign. */
  canManage: boolean
  busy: boolean
  /** The campaign's notes, for [[links]] in the details. */
  notes: Schema<'WikiPageTitleOut'>[]
  onAction: (action: SessionAction, session: GameSession) => void
}

const STATUS_COLOR: Record<GameSession['status'], string> = {
  proposed: 'var(--text-dim)',
  scheduled: 'var(--gold)',
  played: 'var(--success)',
  cancelled: 'var(--danger)',
}

/** One session: where to, when, who is going - or who went - and what to do about it. */
export default function SessionItem({
  session,
  campaignId,
  viewerId,
  canTakePart,
  canManage,
  busy,
  notes,
  onAction,
}: SessionItemProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { status, players, seats, gm } = session
  const ahead = status === 'proposed' || status === 'scheduled'
  const overdue = isOverdue(session)
  const when = formatWhen(session)
  const act = (action: SessionAction) => () => onAction(action, session)
  const noteUrl = (id: string) => `/campaigns/${campaignId}/notes?note=${encodeURIComponent(id)}`

  const mine = players.find((p) => p.user_id === viewerId && p.signed_up)
  const seated = players.filter((p) => p.signed_up && !p.waiting)
  const waiting = players.filter((p) => p.waiting)
  const full = seats != null && seated.length >= seats

  const items: SessionMenuItem[] = []
  const add = (
    action: SessionAction,
    label: string,
    Icon: SessionMenuItem['Icon'],
    danger = false
  ) =>
    items.push({
      key: action,
      label: t(`gameSessions.${label}`),
      Icon,
      danger,
      onClick: act(action),
    })
  if (canManage) {
    if (status === 'proposed') add('schedule', 'schedule', LuCalendarCheck)
    if (status === 'scheduled') add('attendance', 'attendance', LuUserCheck)
    if (status === 'played') add('attendance', 'editAttendance', LuUserCheck)
    if (ahead) add('players', 'choosePlayers', LuUsers)
  }
  if (canTakePart && session.can_edit && status !== 'cancelled') add('edit', 'edit', LuPencil)
  if (canManage) {
    if (status === 'scheduled') add('unschedule', 'unschedule', LuUndo2)
    if (status === 'cancelled') add('reopen', 'reopen', LuUndo2)
    if (ahead) add('callOff', 'callOff', LuBan)
  }
  if (canTakePart && session.can_edit) {
    add('remove', canManage ? 'remove' : 'withdraw', LuTrash2, true)
  }

  return (
    <article
      aria-label={session.title}
      style={{
        border: '1px solid var(--border)',
        borderRadius: 10,
        background: 'var(--bg-deep)',
        padding: '12px 14px',
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
      }}
    >
      <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h3
            style={{
              fontSize: 15,
              fontWeight: 600,
              margin: 0,
              overflowWrap: 'anywhere',
              textDecoration: status === 'cancelled' ? 'line-through' : undefined,
            }}
          >
            {session.title}
          </h3>
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              gap: '2px 14px',
              fontSize: 13,
              color: 'var(--text-dim)',
              marginTop: 3,
            }}
          >
            <span style={{ color: STATUS_COLOR[status], fontWeight: 600 }}>
              {t(`gameSessions.status.${status}`)}
            </span>
            <span>{when ?? t('gameSessions.noDate')}</span>
            <span>{gm ? t('gameSessions.runBy', { name: gm.name }) : t('gameSessions.noGm')}</span>
            {status === 'proposed' && session.created_by && (
              <span>{t('gameSessions.proposedBy', { name: session.created_by.name })}</span>
            )}
          </div>
        </div>
        <SessionMenu label={session.title} items={items} />
      </div>

      {session.details && (
        <div style={{ fontSize: 14 }}>
          <WikiMarkdown
            body={session.details}
            campaignId={campaignId}
            pages={notes}
            headingLevelOffset={3}
            onOpenPage={(target) => {
              if (target) void navigate(noteUrl(target.id))
            }}
          />
        </div>
      )}

      {status === 'played' ? (
        <PlayedPeople players={players} viewerId={viewerId} />
      ) : (
        <>
          <PeopleNames
            label={
              seats == null
                ? t('gameSessions.signedUp', { count: seated.length })
                : t('gameSessions.seats', { taken: seated.length, seats })
            }
            people={seated}
            viewerId={viewerId}
          />
          {waiting.length > 0 && (
            <PeopleNames
              label={t('gameSessions.waitingList', { count: waiting.length })}
              people={waiting}
              viewerId={viewerId}
            />
          )}
        </>
      )}

      {session.reports.length > 0 && (
        <div style={{ fontSize: 13 }}>
          <div style={{ color: 'var(--text-muted)' }}>{t('gameSessions.reports')}</div>
          <ul style={{ margin: '2px 0 0', paddingLeft: 18 }}>
            {session.reports.map((r) => (
              <li key={r.page_id}>
                <Link to={noteUrl(r.page_id)} style={linkBtn}>
                  {r.author_name
                    ? t('gameSessions.reportBy', { title: r.title, name: r.author_name })
                    : r.title}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}

      {canTakePart && (ahead || session.can_report) && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          {overdue && canManage && (
            <>
              <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>
                {t('gameSessions.overdue')}
              </span>
              <button type="button" disabled={busy} onClick={act('attendance')} style={goldBtn}>
                <LuUserCheck size={14} aria-hidden="true" /> {t('gameSessions.attendance')}
              </button>
            </>
          )}
          {ahead && !overdue && !mine && gm?.user_id !== viewerId && (
            <button
              type="button"
              disabled={busy}
              onClick={act('join')}
              style={full ? quietBtn : goldBtn}
            >
              {full ? t('gameSessions.joinWaiting') : t('gameSessions.join')}
            </button>
          )}
          {ahead && mine && (
            <>
              <span style={{ fontSize: 13, color: 'var(--success)' }}>
                {mine.waiting ? t('gameSessions.youAreWaiting') : t('gameSessions.youAreIn')}
              </span>
              <button type="button" disabled={busy} onClick={act('leave')} style={quietBtn}>
                {t('gameSessions.leave')}
              </button>
            </>
          )}
          {session.can_report && (
            <button type="button" disabled={busy} onClick={act('report')} style={quietBtn}>
              <LuNotebookPen size={14} aria-hidden="true" /> {t('gameSessions.writeReport')}
            </button>
          )}
        </div>
      )}
    </article>
  )
}
