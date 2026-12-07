import { useTranslation } from 'react-i18next'
import { ghostBtn, goldBtn, card } from './characterStyles'
import type { SheetDocument } from './LayoutRenderer'
import { draftChanges } from './sheetDraft'
import type { SheetDraft } from './sheetDraft'

interface Props {
  draft: SheetDraft | null
  document: SheetDocument | null
  data: Record<string, unknown>
  /** The character's `updated_at` now, to tell whether it was saved since. */
  updatedAt: string | null
  readOnly: boolean
  onRestore: () => void
  onDiscard: () => void
}

/**
 * Edits that failed to save the last time this sheet closed, offered back.
 *
 * Asked rather than restored outright: the sheet may have been saved from
 * another device since, and restoring would put the older values over it.
 */
export default function UnsavedDraftNotice({
  draft,
  document,
  data,
  updatedAt,
  readOnly,
  onRestore,
  onDiscard,
}: Props) {
  const { t, i18n } = useTranslation()
  if (!draft || readOnly) return null

  // Fields by their labels. Names starting with `_` are the sheet's own
  // bookkeeping (overrides, choices put off), which no player would recognise.
  const labels = draftChanges(draft, data)
    .filter((name) => !name.startsWith('_'))
    .map((name) => document?.fields?.[name]?.label || name)
  const outdated = draft.updatedAt !== updatedAt

  return (
    <div
      role="status"
      style={{
        ...card,
        display: 'flex',
        flexDirection: 'column',
        gap: 6,
        padding: 12,
        marginBottom: 20,
        borderColor: 'var(--warning)',
        fontSize: 13,
      }}
    >
      <strong>{t('characters.draft.heading')}</strong>
      {labels.length ? (
        <span>{t('characters.draft.fields', { fields: labels.join(', ') })}</span>
      ) : null}
      <span style={{ color: 'var(--text-dim)' }}>
        {t('characters.draft.savedAt', {
          date: new Date(draft.savedAt).toLocaleString(i18n.language),
        })}
        {outdated && ` ${t('characters.draft.outdated')}`}
      </span>
      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
        <button type="button" style={ghostBtn} onClick={onDiscard}>
          {t('characters.draft.discard')}
        </button>
        <button type="button" style={goldBtn} onClick={onRestore}>
          {t('characters.draft.restore')}
        </button>
      </div>
    </div>
  )
}
