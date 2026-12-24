import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { usePrintMode } from './print/printMode'

interface Props {
  name: string
  /** The entry's one-line summary, under its name. */
  summary?: string
  /** A pick whose entry isn't installed here. */
  missing?: boolean
  expanded: boolean
  onToggle: () => void
}

/**
 * A `content_list` row's name, which opens the entry - or, on paper, where
 * there is nothing to open, just the name.
 */
export default function ContentListName({ name, summary, missing, expanded, onToggle }: Props) {
  const { t } = useTranslation()
  const print = usePrintMode()
  const text = (
    <>
      <span style={{ display: 'block', fontWeight: 600, fontSize: 13 }}>
        {print ? null : (
          <span aria-hidden="true" style={{ marginRight: 4, color: 'var(--text-muted)' }}>
            {expanded ? '▾' : '▸'}
          </span>
        )}
        {/* Its own element, so the name stays a clean text on its own - for a
            screen reader, and for finding it. */}
        <span>{name}</span>
        {missing && !print ? (
          <span style={{ color: 'var(--warning)', fontSize: 11, marginLeft: 6 }}>
            {t('characters.entryMissing')}
          </span>
        ) : null}
      </span>
      {summary ? (
        <span style={{ display: 'block', fontSize: 11, color: 'var(--text-muted)' }}>
          {summary}
        </span>
      ) : null}
    </>
  )
  // A blank row keeps enough height to write in.
  if (print) return name ? text : <span style={{ display: 'block', height: 22 }} />
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={expanded}
      aria-label={t(expanded ? 'characters.hideEntry' : 'characters.showEntry', { name })}
      style={nameButton}
    >
      {text}
    </button>
  )
}

const nameButton: CSSProperties = {
  background: 'none',
  border: 'none',
  padding: 0,
  color: 'var(--text)',
  textAlign: 'left',
  cursor: 'pointer',
  font: 'inherit',
  width: '100%',
}
