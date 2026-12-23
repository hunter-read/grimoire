import type { Schema } from '../../api'
import usePeopleSearch, { memberText } from './usePeopleSearch'

export interface ResourceShareListProps {
  label: string
  members: readonly Schema<'CampaignMemberOut'>[]
  sharedIds: readonly string[]
  onChange: (sharedIds: string[]) => void
}

/** Which players a private resource is shared with: a checkbox each. */
export default function ResourceShareList({
  label,
  members,
  sharedIds,
  onChange,
}: ResourceShareListProps) {
  const { shown, search, noMatch } = usePeopleSearch(members, memberText, { maxWidth: 260 })
  return (
    <div
      // The row around it opens the resource when clicked.
      onClick={(e) => e.stopPropagation()}
      role="group"
      aria-label={label}
      style={{ marginTop: 2 }}
    >
      {search}
      {noMatch}
      <div
        style={{ display: 'flex', flexWrap: 'wrap', gap: 10, maxHeight: 132, overflowY: 'auto' }}
      >
        {shown.map((m) => (
          <label
            key={m.user_id}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              fontSize: 11,
              color: 'var(--text-muted)',
              cursor: 'pointer',
            }}
          >
            <input
              type="checkbox"
              checked={sharedIds.includes(m.user_id)}
              onChange={(e) =>
                onChange(
                  e.target.checked
                    ? [...sharedIds, m.user_id]
                    : sharedIds.filter((id) => id !== m.user_id)
                )
              }
            />
            {m.character_name || m.display_name || m.username}
          </label>
        ))}
      </div>
    </div>
  )
}
