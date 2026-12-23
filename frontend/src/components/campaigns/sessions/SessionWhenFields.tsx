import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { inputStyle, USER_TZ } from '../_scheduleShared'
import { fieldLabel } from './sessionStyles'

export interface SessionWhenFieldsProps {
  date: string
  time: string
  required?: boolean
  onDate: (date: string) => void
  onTime: (time: string) => void
}

/** A session's date and start time, in the reader's own time zone. */
export default function SessionWhenFields({
  date,
  time,
  required,
  onDate,
  onTime,
}: SessionWhenFieldsProps) {
  const { t } = useTranslation()
  const id = useId()
  const style = { ...inputStyle, width: '100%' }
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14 }}>
      <div style={{ flex: '1 1 150px' }}>
        <label htmlFor={`${id}-date`} style={fieldLabel}>
          {t('gameSessions.form.date')}
        </label>
        <input
          id={`${id}-date`}
          type="date"
          value={date}
          required={required}
          onChange={(e) => onDate(e.target.value)}
          style={style}
        />
      </div>
      <div style={{ flex: '1 1 150px' }}>
        <label htmlFor={`${id}-time`} style={fieldLabel}>
          {t('gameSessions.form.time', { tz: USER_TZ })}
        </label>
        <input
          id={`${id}-time`}
          type="time"
          value={time}
          disabled={!date}
          onChange={(e) => onTime(e.target.value)}
          style={style}
        />
      </div>
    </div>
  )
}
