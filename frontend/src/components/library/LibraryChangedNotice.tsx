import { useTranslation } from 'react-i18next'
import { LuRefreshCw } from 'react-icons/lu'

interface LibraryChangedNoticeProps {
  onShow: () => void
}

/** Says a scan changed what this page lists, and loads it when asked to. */
export default function LibraryChangedNotice({ onShow }: LibraryChangedNoticeProps) {
  const { t } = useTranslation()
  return (
    <div
      role="status"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: 8,
        padding: '8px 12px',
        marginBottom: 16,
        background: 'var(--bg-card)',
        border: '1px solid var(--gold)',
        borderRadius: 8,
        fontSize: 13,
      }}
    >
      {t('library.changed.message')}
      <button
        type="button"
        onClick={onShow}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 6,
          padding: '6px 12px',
          borderRadius: 6,
          border: '1px solid var(--border)',
          background: 'transparent',
          color: 'var(--text)',
          fontSize: 13,
          cursor: 'pointer',
        }}
      >
        <LuRefreshCw size={13} aria-hidden="true" /> {t('library.changed.show')}
      </button>
    </div>
  )
}
