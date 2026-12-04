import { useTranslation } from 'react-i18next'
import { ghostBtn } from './wikiShared'

interface DraftNoticeProps {
  message: string
  onReview: () => void
}

/** Says that unsaved notes are waiting in this browser, and opens them. */
export default function DraftNotice({ message, onReview }: DraftNoticeProps) {
  const { t } = useTranslation()
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: 8,
        flexShrink: 0,
        padding: '8px 12px',
        marginBottom: 10,
        background: 'var(--bg-card)',
        border: '1px solid var(--gold)',
        borderRadius: 8,
        fontSize: 13,
      }}
    >
      {message}
      <button type="button" onClick={onReview} style={ghostBtn}>
        {t('wiki.draft.review')}
      </button>
    </div>
  )
}
