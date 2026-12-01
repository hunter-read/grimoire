import { useTranslation } from 'react-i18next'
import { LuLink } from 'react-icons/lu'
import type { Schema } from '../../api'

type BrowseEntry = Schema<'BrowseEntry'>

export interface LinkedNoteProps {
  entry: BrowseEntry
}

/**
 * Stands in for move / rename / delete in the row menu of a linked entry
 * (issue #978).
 *
 * Grimoire reads through symbolic links and never writes through one, so those
 * actions are not offered. Leaving the gap unexplained would read as a bug, so
 * this says why, and where the link points. For a broken link it says what is
 * most likely wrong: a host folder that is not mounted into the container.
 */
export default function LinkedNote({ entry }: LinkedNoteProps) {
  const { t } = useTranslation()
  return (
    <div
      data-testid="linked-note"
      style={{
        display: 'flex',
        gap: 8,
        padding: '7px 10px',
        maxWidth: 280,
        fontSize: 12,
        color: 'var(--text-muted)',
        lineHeight: 1.4,
      }}
    >
      <LuLink size={13} style={{ flexShrink: 0, marginTop: 2 }} />
      <span>
        {entry.link_target ? t('files.linkReadOnly') : t('files.linkedReadOnly')}
        {entry.link_target && (
          <span
            style={{ display: 'block', marginTop: 4, wordBreak: 'break-all' }}
            data-testid="linked-target"
          >
            {t('files.linkTarget', { target: entry.link_target })}
          </span>
        )}
        {entry.broken_link && (
          <span style={{ display: 'block', marginTop: 4, color: 'var(--danger)' }}>
            {t('files.brokenLinkHint')}
          </span>
        )}
      </span>
    </div>
  )
}
