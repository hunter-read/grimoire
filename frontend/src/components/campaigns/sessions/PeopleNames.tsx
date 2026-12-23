import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Schema } from '../../../api'
import { linkBtn } from './sessionStyles'

/** More names than this fold away behind a button. */
export const NAMES_SHOWN = 8

export interface PeopleNamesProps {
  label: string
  people: Schema<'GameSessionPlayerOut'>[]
  viewerId?: string
}

/** A captioned line of a session's people, the viewer's own name in bold. */
export default function PeopleNames({ label, people, viewerId }: PeopleNamesProps) {
  const { t } = useTranslation()
  const [all, setAll] = useState(false)
  const shown = all || people.length <= NAMES_SHOWN + 1 ? people : people.slice(0, NAMES_SHOWN)
  return (
    <div style={{ fontSize: 13, lineHeight: 1.5, overflowWrap: 'anywhere' }}>
      <span style={{ color: 'var(--text-muted)' }}>{label}: </span>
      {people.length === 0 && t('gameSessions.nobody')}
      {shown.map((p, i) => (
        <span key={p.user_id}>
          {i > 0 && ', '}
          <span
            title={p.character_name ?? undefined}
            style={{ fontWeight: p.user_id === viewerId ? 700 : undefined }}
          >
            {p.name}
          </span>
        </span>
      ))}
      {people.length > NAMES_SHOWN + 1 && (
        <>
          {' '}
          <button type="button" onClick={() => setAll((a) => !a)} style={linkBtn}>
            {all
              ? t('gameSessions.fewer')
              : t('gameSessions.more', { count: people.length - NAMES_SHOWN })}
          </button>
        </>
      )}
    </div>
  )
}
