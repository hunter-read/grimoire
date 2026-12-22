import { useState, useRef, useEffect, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuTag, LuLibrary, LuPencil, LuGrid2X2Plus, LuCombine } from 'react-icons/lu'

/**
 * Sticky bottom action bar shown while a library view is in bulk-select mode.
 *
 * Renders the selection count, an inline "tag" input (when `onApplyTags` is
 * given), buttons for the other bulk actions, and a Done button. The view owns
 * the action handlers and any modals they open.
 *
 * `onMerge` adds Merge (issue #589). It is shown whenever the view can merge
 * and enabled by `canMerge` - two or more items of one type - so the button
 * stays put while the selection grows rather than appearing at the second
 * click; `mergeHint` says why it is disabled.
 */
interface Props {
  count: number
  onApplyTags?: (tags: string[]) => unknown
  onAddToCampaign?: () => void
  onBulkEdit?: () => void
  onAddToSoundboard?: () => void
  onMerge?: () => void
  canMerge?: boolean
  mergeHint?: string
  onDone: () => void
  applying?: boolean
}

export default function BulkActionBar({
  count,
  onApplyTags,
  onAddToCampaign,
  onBulkEdit,
  onAddToSoundboard,
  onMerge,
  canMerge = false,
  mergeHint,
  onDone,
  applying = false,
}: Props) {
  const { t } = useTranslation()
  const [tagInput, setTagInput] = useState('')
  const [error, setError] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)

  // Focus the tag input once, when the bar appears with select mode, so tags
  // can be typed straight away. Only then: the views pass a fresh onApplyTags
  // on every render, and keying this on it pulled focus back here 50 ms after
  // any render - out of an open dialog, off a card just selected from the
  // keyboard, out of the search box mid-word. And only if focus is still where
  // it was when the bar appeared: on a slow machine the delay can outlast a
  // click into a card or a dialog, and that focus is the user's.
  const offersTags = useRef(Boolean(onApplyTags))
  useEffect(() => {
    if (!offersTags.current) return undefined
    const before = document.activeElement
    const timer = setTimeout(() => {
      if (document.activeElement === before) inputRef.current?.focus()
    }, 50)
    return () => clearTimeout(timer)
  }, [])

  const disabled = count === 0

  const applyTags = async () => {
    const tags = tagInput
      .split(',')
      .map((tag) => tag.trim().toLowerCase())
      .filter(Boolean)
    if (!tags.length || disabled || applying || !onApplyTags) return
    setError('')
    try {
      await onApplyTags(tags)
    } catch (e) {
      // Keep what was typed so the tags can be retried as they are.
      setError((e as Error | undefined)?.message || t('common.error'))
      return
    }
    setTagInput('')
    inputRef.current?.focus()
  }

  return (
    <>
      <style>{`
        .bulk-bar { display: grid; grid-template-areas: 'count input' 'actions actions'; grid-template-columns: auto 1fr; gap: 8px; }
        .bulk-bar-actions { grid-area: actions; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
        @media (min-width: 640px) {
          .bulk-bar { grid-template-areas: 'count input actions'; grid-template-columns: auto minmax(0, 360px) 1fr; align-items: center; }
          .bulk-bar-actions { justify-content: flex-end; }
        }
      `}</style>
      <div
        className="bulk-bar"
        style={{
          position: 'sticky',
          bottom: 0,
          zIndex: 200,
          background: 'var(--bg-panel)',
          borderTop: '1px solid var(--border)',
          padding: '12px 16px',
          boxSizing: 'border-box',
        }}
      >
        <span
          style={{
            gridArea: 'count',
            fontSize: 14,
            color: count > 0 ? 'var(--text)' : 'var(--text-muted)',
            alignSelf: 'center',
            whiteSpace: 'nowrap',
          }}
        >
          {count > 0 ? t('common.selected', { count }) : t('common.nothingSelected')}
        </span>

        {onApplyTags && (
          <input
            ref={inputRef}
            type="text"
            aria-label={t('bulk.tagsPlaceholder')}
            value={tagInput}
            onChange={(e) => setTagInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void applyTags()
            }}
            placeholder={t('bulk.tagsPlaceholder')}
            style={{ gridArea: 'input', fontSize: 14, width: '100%', boxSizing: 'border-box' }}
          />
        )}

        {error && (
          <span role="alert" style={{ gridColumn: '1 / -1', fontSize: 13, color: 'var(--danger)' }}>
            {error}
          </span>
        )}

        <div className="bulk-bar-actions">
          {onApplyTags && (
            <button
              onClick={() => void applyTags()}
              disabled={!tagInput.trim() || disabled || applying}
              style={{
                ...goldBtn,
                opacity: !tagInput.trim() || disabled || applying ? 0.5 : 1,
              }}
            >
              <LuTag size={13} />
              {applying ? t('bulk.applying') : t('bulk.addTags')}
            </button>
          )}
          {onAddToCampaign && (
            <button
              onClick={onAddToCampaign}
              disabled={disabled}
              style={{ ...toolBtn, opacity: disabled ? 0.5 : 1 }}
            >
              <LuLibrary size={13} />
              {t('bulk.addToCampaign')}
            </button>
          )}
          {onAddToSoundboard && (
            <button
              onClick={onAddToSoundboard}
              disabled={disabled}
              style={{ ...toolBtn, opacity: disabled ? 0.5 : 1 }}
            >
              <LuGrid2X2Plus size={13} />
              {t('soundboard.addSelected')}
            </button>
          )}
          {onMerge && (
            <button
              onClick={onMerge}
              disabled={!canMerge}
              title={canMerge ? undefined : mergeHint}
              style={{ ...toolBtn, opacity: canMerge ? 1 : 0.5 }}
            >
              <LuCombine size={13} />
              {t('merge.action')}
            </button>
          )}
          {onBulkEdit && (
            <button
              onClick={onBulkEdit}
              disabled={disabled}
              style={{ ...toolBtn, opacity: disabled ? 0.5 : 1 }}
            >
              <LuPencil size={13} />
              {t('bulk.edit')}
            </button>
          )}
          <button onClick={onDone} style={toolBtn}>
            {t('common.done')}
          </button>
        </div>
      </div>
    </>
  )
}

const toolBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '7px 14px',
  borderRadius: 6,
  fontSize: 13,
  background: 'var(--bg-card)',
  color: 'var(--text-dim)',
  border: '1px solid var(--border)',
  cursor: 'pointer',
}
const goldBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '7px 18px',
  borderRadius: 6,
  fontSize: 14,
  cursor: 'pointer',
  background: 'var(--gold-dim)',
  color: 'var(--bg-deep)',
  border: 'none',
}
