import { useId, useRef, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import useDialogFocus from '../../../hooks/useDialogFocus'
import { dangerBtn, submitBtn } from '../_scheduleShared'

export interface SessionDialogProps {
  title: string
  submitLabel: string
  busy: boolean
  error?: string | null
  onSubmit: () => void
  onClose: () => void
  children: ReactNode
}

/** The frame the session dialogs share: a form whose fields scroll between a
 * fixed title and fixed buttons, so both stay in reach on a phone. */
export default function SessionDialog({
  title,
  submitLabel,
  busy,
  error,
  onSubmit,
  onClose,
  children,
}: SessionDialogProps) {
  const { t } = useTranslation()
  const dialogRef = useRef<HTMLFormElement>(null)
  const titleId = useId()
  useDialogFocus(dialogRef, { onClose })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!busy) onSubmit()
  }

  return createPortal(
    <div
      // No closing on a click outside: it would throw away what was typed.
      style={{
        position: 'fixed',
        inset: 0,
        background: 'var(--shadow)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 2100,
        padding: 16,
      }}
    >
      <form
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onSubmit={submit}
        style={{
          background: 'var(--bg-panel)',
          border: '1px solid var(--border)',
          borderRadius: 12,
          width: '100%',
          maxWidth: 520,
          maxHeight: '100%',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <h2 id={titleId} style={{ margin: 0, padding: '20px 24px 12px', fontSize: 18 }}>
          {title}
        </h2>
        <div
          style={{
            padding: '4px 24px',
            overflowY: 'auto',
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            gap: 14,
          }}
        >
          {children}
        </div>
        <div style={{ padding: '14px 24px 20px' }}>
          {error && (
            <p role="alert" style={{ color: 'var(--danger)', fontSize: 13, margin: '0 0 10px' }}>
              {error}
            </p>
          )}
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="submit" disabled={busy} style={submitBtn}>
              {submitLabel}
            </button>
            <button
              type="button"
              onClick={onClose}
              style={{ ...dangerBtn, color: 'var(--text-dim)' }}
            >
              {t('common.cancel')}
            </button>
          </div>
        </div>
      </form>
    </div>,
    document.body
  )
}
