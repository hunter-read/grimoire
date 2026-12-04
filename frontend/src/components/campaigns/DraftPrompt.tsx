import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { NoteDraft } from './usePageSaver'
import { ghostBtn, goldBtn } from './wikiShared'

interface DraftPromptProps {
  draft: NoteDraft
  /** The stored page has been saved since the draft was written. */
  outdated: boolean
  onRestore: () => void
  onDiscard: () => void
}

/** Offers back an unsaved edit found in the browser, before the editor opens. */
export default function DraftPrompt({ draft, outdated, onRestore, onDiscard }: DraftPromptProps) {
  const { t, i18n } = useTranslation()
  const { title, body } = draft.fields
  // It takes the place of what was clicked, so focus has to be brought here.
  const headingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => headingRef.current?.focus(), [])
  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <h2
        ref={headingRef}
        tabIndex={-1}
        className="focus-target"
        style={{ fontSize: 18, fontWeight: 700, margin: 0 }}
      >
        {t('wiki.draft.heading', { title: title.trim() || t('wiki.untitled') })}
      </h2>
      <p style={{ margin: 0, fontSize: 13, color: 'var(--text-dim)' }}>
        {t('wiki.draft.savedAt', {
          date: new Date(draft.savedAt).toLocaleString(i18n.language),
        })}
        {outdated && ` ${t('wiki.draft.outdated')}`}
      </p>
      <pre
        // Scrolls, so it has to be reachable without a mouse.
        tabIndex={0}
        aria-label={t('wiki.draft.text')}
        style={{
          margin: 0,
          padding: '12px 14px',
          maxHeight: 320,
          overflow: 'auto',
          whiteSpace: 'pre-wrap',
          background: 'var(--bg-card)',
          border: '1px solid var(--border)',
          borderRadius: 10,
          fontSize: 13,
        }}
      >
        {body}
      </pre>
      <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
        <button type="button" onClick={onDiscard} style={ghostBtn}>
          {t('wiki.draft.discard')}
        </button>
        <button type="button" onClick={onRestore} style={goldBtn}>
          {t('wiki.draft.restore')}
        </button>
      </div>
    </section>
  )
}
