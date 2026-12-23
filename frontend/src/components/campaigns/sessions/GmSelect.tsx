import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import type { Schema } from '../../../api'
import { inputStyle } from '../_scheduleShared'
import type { GameSession } from './sessionWhen'
import { fieldLabel } from './sessionStyles'

export interface GmSelectProps {
  gms: Schema<'CampaignOut'>['gms']
  /** Who runs it now: kept on the list even once they are no longer a GM. */
  current?: GameSession['gm']
  value: string
  onChange: (userId: string) => void
}

/** Which of the campaign's GMs runs a session, or nobody. */
export default function GmSelect({ gms, current, value, onChange }: GmSelectProps) {
  const { t } = useTranslation()
  const id = useId()
  const past = current && !gms.some((gm) => gm.user_id === current.user_id) ? current : null
  return (
    <div>
      <label htmlFor={id} style={fieldLabel}>
        {t('gameSessions.form.gm')}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        style={{ ...inputStyle, width: '100%' }}
      >
        <option value="">{t('gameSessions.form.anyGm')}</option>
        {past && <option value={past.user_id}>{past.name}</option>}
        {gms.map((gm) => (
          <option key={gm.user_id} value={gm.user_id}>
            {gm.display_name}
          </option>
        ))}
      </select>
    </div>
  )
}
