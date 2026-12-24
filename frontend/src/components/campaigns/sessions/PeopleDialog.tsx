import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { campaigns, type Schema } from '../../../api'
import useAsyncAction from '../../../hooks/useAsyncAction'
import { inputStyle, USER_TZ } from '../_scheduleShared'
import usePeopleSearch, { memberText } from '../usePeopleSearch'
import GmSelect from './GmSelect'
import SessionDialog from './SessionDialog'
import SessionWhenFields from './SessionWhenFields'
import { localDate } from '../../../utils/localDate'
import type { GameSession } from './sessionWhen'
import { checkLabel, fieldLabel } from './sessionStyles'

type Person = Pick<
  Schema<'CampaignMemberOut'>,
  'user_id' | 'username' | 'display_name' | 'character_name'
>

export interface PeopleDialogProps {
  campaign: Schema<'CampaignOut'>
  viewerId?: string
  /**
   * `players`: who is signed up for a session ahead. `attendance`: who came to
   * one, which records it as played - a new one when there is no `session`.
   */
  mode: 'players' | 'attendance'
  session?: GameSession
  onClose: () => void
  onSaved: () => void
}

/**
 * Picking a session's people out of the whole table. The ones already on it
 * come first, and a long table can be searched: an open one may have fifty.
 */
export default function PeopleDialog({
  campaign,
  viewerId,
  mode,
  session,
  onClose,
  onSaved,
}: PeopleDialogProps) {
  const { t } = useTranslation()
  const id = useId()
  const recording = mode === 'attendance'
  const [title, setTitle] = useState('')
  const [date, setDate] = useState(() => (session ? '' : localDate(new Date())))
  const [time, setTime] = useState('')
  const [gmId, setGmId] = useState(session ? (session.gm?.user_id ?? '') : (viewerId ?? ''))
  const [chosen, setChosen] = useState<Set<string>>(() => startWith(session, recording))
  const [expected, setExpected] = useState(false)
  // Once somebody is ticked by hand, another date no longer picks for them.
  const touched = useRef(false)
  const { run, busy, error } = useAsyncAction()

  const [people] = useState(() => peopleFor(campaign, session))
  // A new record starts with whoever said they could make that date.
  useEffect(() => {
    if (session || !date) return
    let cancelled = false
    campaigns
      .getAvailabilityOn(campaign.id, date)
      .then(({ answers }) => {
        if (cancelled || touched.current) return
        // Somebody who has left since may have answered too.
        const here = new Set(people.map((p) => p.user_id))
        const coming = answers
          .filter((a) => a.status === 'available' && here.has(a.user_id))
          .map((a) => a.user_id)
        setChosen(new Set(coming))
        setExpected(coming.length > 0)
      })
      .catch(() => {
        // Nobody is picked, and they can still be ticked one by one.
      })
    return () => {
      cancelled = true
    }
  }, [campaign.id, session, date, people])

  const { shown, search, noMatch } = usePeopleSearch(
    people.filter((p) => p.user_id !== gmId),
    memberText
  )
  const signedUp = new Set(session?.players.filter((p) => p.signed_up).map((p) => p.user_id))
  const picked = [...chosen].filter((userId) => userId !== gmId)

  const toggle = (userId: string) => {
    touched.current = true
    setExpected(false)
    setChosen((prev) => {
      const next = new Set(prev)
      if (!next.delete(userId)) next.add(userId)
      return next
    })
  }

  const save = () =>
    run(async () => {
      if (!session) {
        await campaigns.createGameSession(campaign.id, {
          title: title.trim(),
          details: '',
          status: 'played',
          session_date: date,
          time_local: time || null,
          timezone: time ? USER_TZ : null,
          gm_id: gmId || null,
          join: false,
          attended: picked,
        })
      } else if (recording) {
        await campaigns.recordAttendance(campaign.id, session.id, {
          user_ids: picked,
          gm_id: gmId || null,
        })
      } else {
        // As changes, so somebody signing up meanwhile stays signed up.
        await campaigns.choosePlayers(campaign.id, session.id, {
          add: picked.filter((userId) => !signedUp.has(userId)),
          remove: [...signedUp].filter((userId) => !chosen.has(userId)),
        })
      }
      onSaved()
      onClose()
    })

  const heading = !session ? 'recordTitle' : recording ? 'attendanceTitle' : 'playersTitle'
  return (
    <SessionDialog
      title={t(`gameSessions.people.${heading}`, { title: session?.title })}
      submitLabel={t('common.save')}
      busy={busy}
      error={error}
      onSubmit={() => void save()}
      onClose={onClose}
    >
      {!session && (
        <>
          <div>
            <label htmlFor={`${id}-title`} style={fieldLabel}>
              {t('gameSessions.form.name')}
            </label>
            <input
              id={`${id}-title`}
              value={title}
              required
              maxLength={255}
              placeholder={t('gameSessions.form.namePlaceholder')}
              onChange={(e) => setTitle(e.target.value)}
              style={{ ...inputStyle, width: '100%' }}
            />
          </div>
          <SessionWhenFields date={date} time={time} required onDate={setDate} onTime={setTime} />
        </>
      )}
      {recording && (
        <GmSelect gms={campaign.gms} current={session?.gm} value={gmId} onChange={setGmId} />
      )}
      <fieldset style={{ border: 'none', margin: 0, padding: 0, minWidth: 0 }}>
        <legend style={{ ...fieldLabel, padding: 0 }}>
          {t('gameSessions.people.list')} -{' '}
          <span role="status">{t('gameSessions.people.chosen', { count: picked.length })}</span>
        </legend>
        {expected && (
          <p style={{ fontSize: 12, color: 'var(--text-muted)', margin: '0 0 8px' }}>
            {t('gameSessions.people.expected')}
          </p>
        )}
        {search}
        {noMatch}
        <div style={{ maxHeight: 280, overflowY: 'auto' }}>
          {shown.map((p) => (
            <label key={p.user_id} style={{ ...checkLabel, padding: '6px 2px' }}>
              <input
                type="checkbox"
                checked={chosen.has(p.user_id)}
                onChange={() => toggle(p.user_id)}
              />
              <span style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
                {p.display_name || p.username}
                {p.character_name && (
                  <span style={{ color: 'var(--text-muted)' }}> ({p.character_name})</span>
                )}
              </span>
              {recording && signedUp.has(p.user_id) && (
                <span style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--text-muted)' }}>
                  {t('gameSessions.people.signedUp')}
                </span>
              )}
            </label>
          ))}
        </div>
      </fieldset>
    </SessionDialog>
  )
}

/** Who is ticked at first: those on record, or else those with a seat. */
function startWith(session: GameSession | undefined, recording: boolean): Set<string> {
  const players = session?.players ?? []
  const on = !recording
    ? players.filter((p) => p.signed_up)
    : session?.status === 'played'
      ? players.filter((p) => p.attended)
      : players.filter((p) => p.signed_up && !p.waiting)
  return new Set(on.map((p) => p.user_id))
}

/** The session's own people, then everybody else who has joined, by name. */
function peopleFor(campaign: Schema<'CampaignOut'>, session?: GameSession): Person[] {
  const own: Person[] = (session?.players ?? []).map((p) => ({
    user_id: p.user_id,
    username: p.name,
    display_name: p.name,
    character_name: p.character_name,
  }))
  const known = new Set(own.map((p) => p.user_id))
  const name = (p: Person) => p.display_name || p.username
  const rest = campaign.members
    .filter((m) => m.status === 'accepted' && !known.has(m.user_id))
    .map((m) => ({ ...m, character_name: m.role === 'gm' ? null : m.character_name }))
    .sort((a, b) => name(a).localeCompare(name(b)))
  return [...own, ...rest]
}
