import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { campaigns, type Schema } from '../../../api'
import useAsyncAction from '../../../hooks/useAsyncAction'
import { inputStyle, USER_TZ } from '../_scheduleShared'
import GmSelect from './GmSelect'
import SessionDialog from './SessionDialog'
import SessionWhenFields from './SessionWhenFields'
import { whenHere, type GameSession } from './sessionWhen'
import { checkLabel, fieldLabel } from './sessionStyles'

export interface SessionFormProps {
  campaign: Pick<Schema<'CampaignOut'>, 'id' | 'gms'>
  viewerId?: string
  canManage: boolean
  /** The session to change; none to propose a new one. */
  session?: GameSession
  /** Put it on the calendar as well as saving it. */
  scheduling?: boolean
  onClose: () => void
  onSaved: () => void
}

/** Proposing a session, changing one, or - for a GM - scheduling it. */
export default function SessionForm({
  campaign,
  viewerId,
  canManage,
  session,
  scheduling = false,
  onClose,
  onSaved,
}: SessionFormProps) {
  const { t } = useTranslation()
  const id = useId()
  const was = session ? whenHere(session) : { date: '', time: '' }
  const [title, setTitle] = useState(session?.title ?? '')
  const [details, setDetails] = useState(session?.details ?? '')
  const [date, setDate] = useState(was.date)
  const [time, setTime] = useState(was.time)
  const [seats, setSeats] = useState(session?.seats ? String(session.seats) : '')
  // Whoever schedules a session nobody runs yet most likely means to.
  const viewerRuns = campaign.gms.some((gm) => gm.user_id === viewerId)
  const [gmId, setGmId] = useState(
    session?.gm?.user_id ?? (scheduling && viewerRuns ? (viewerId ?? '') : '')
  )
  const [now, setNow] = useState(scheduling)
  const [join, setJoin] = useState(!canManage)
  const { run, busy, error } = useAsyncAction()

  const needsDate = now || (!!session && ['scheduled', 'played'].includes(session.status))
  const joining = !session && join && !(gmId && gmId === viewerId)

  const save = () =>
    run(async () => {
      const when = date
        ? { session_date: date, time_local: time || null, timezone: time ? USER_TZ : null }
        : { session_date: null, time_local: null, timezone: null }
      // Left as it is unless changed: saved again it would move to this
      // person's time zone, which is not theirs to pick.
      const moved = !session || date !== was.date || time !== was.time
      const fields = {
        title: title.trim(),
        details,
        seats: seats ? Number(seats) : null,
        ...(moved ? when : {}),
        ...(canManage ? { gm_id: gmId || null } : {}),
      }
      if (session) {
        await campaigns.updateGameSession(campaign.id, session.id, {
          ...fields,
          ...(scheduling ? { status: 'scheduled' as const } : {}),
        })
      } else {
        await campaigns.createGameSession(campaign.id, {
          ...fields,
          join: joining,
          status: now ? 'scheduled' : 'proposed',
        })
      }
      onSaved()
      onClose()
    })

  const heading = scheduling ? 'scheduleTitle' : session ? 'editTitle' : 'proposeTitle'
  const submitLabel = now
    ? t('gameSessions.form.submitSchedule')
    : session
      ? t('common.save')
      : t('gameSessions.form.submitPropose')
  const wide = { ...inputStyle, width: '100%' }

  return (
    <SessionDialog
      title={t(`gameSessions.form.${heading}`)}
      submitLabel={submitLabel}
      busy={busy}
      error={error}
      onSubmit={() => void save()}
      onClose={onClose}
    >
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
          style={wide}
        />
      </div>
      <div>
        <label htmlFor={`${id}-details`} style={fieldLabel}>
          {t('gameSessions.form.details')}
        </label>
        <textarea
          id={`${id}-details`}
          value={details}
          rows={4}
          maxLength={10000}
          aria-describedby={`${id}-hint`}
          onChange={(e) => setDetails(e.target.value)}
          style={{ ...wide, resize: 'vertical' }}
        />
        <div id={`${id}-hint`} style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
          {t('gameSessions.form.detailsHint')}
        </div>
      </div>
      <SessionWhenFields
        date={date}
        time={time}
        required={needsDate}
        onDate={setDate}
        onTime={setTime}
      />
      <div>
        <label htmlFor={`${id}-seats`} style={fieldLabel}>
          {t('gameSessions.form.seats')}
        </label>
        <input
          id={`${id}-seats`}
          type="number"
          inputMode="numeric"
          min={1}
          max={100}
          value={seats}
          placeholder={t('gameSessions.form.seatsPlaceholder')}
          onChange={(e) => setSeats(e.target.value)}
          style={wide}
        />
      </div>
      {canManage && (
        <GmSelect gms={campaign.gms} current={session?.gm} value={gmId} onChange={setGmId} />
      )}
      {!session && (
        <label style={checkLabel}>
          <input
            type="checkbox"
            checked={joining}
            disabled={!!gmId && gmId === viewerId}
            onChange={(e) => setJoin(e.target.checked)}
          />
          {t('gameSessions.form.join')}
        </label>
      )}
      {!session && canManage && (
        <label style={checkLabel}>
          <input type="checkbox" checked={now} onChange={(e) => setNow(e.target.checked)} />
          {t('gameSessions.form.scheduleNow')}
        </label>
      )}
    </SessionDialog>
  )
}
