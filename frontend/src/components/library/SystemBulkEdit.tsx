import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { bulk, type Schema } from '../../api'
import BulkEditModal from '../BulkEditModal'
import type { BulkPatch } from '../bulkEditDrafts'
import LoadError from '../LoadError'
import Spinner from '../Spinner'
import useDialogFocus from '../../hooks/useDialogFocus'

type SystemSummary = Schema<'SystemSummary'>

export interface SystemBulkEditProps {
  /** The selected systems, in the order the editor steps through them. */
  ids: string[]
  onClose: () => void
  onSaved: (edited: Record<string, BulkPatch>) => void
}

/**
 * Bulk edit for a selection of systems, read whole before the form opens.
 *
 * The Library lists only the start of each description, so an editor seeded
 * from its rows treated the cut text as the description, and saving it - or
 * applying it to all - replaced the whole text with the first few hundred
 * characters. The selection is read again, in one request, and the form opens
 * only once every row has arrived whole. If they cannot be read, there is
 * nothing to save: the dialog says so and offers to try again.
 */
export default function SystemBulkEdit({ ids, onClose, onSaved }: SystemBulkEditProps) {
  const { t } = useTranslation()
  // The selection as it was when the editor opened.
  const [wanted] = useState(ids)
  const [rows, setRows] = useState<SystemSummary[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const dialogRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  useDialogFocus(dialogRef, { onClose })

  useEffect(() => {
    let current = true
    setFailed(false)
    bulk
      .readSystems(wanted)
      .then((found) => {
        if (!current) return
        // In the order they were selected, as the editor steps through them.
        const order = new Map(wanted.map((id, i) => [id, i]))
        const sorted = [...found].sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0))
        if (sorted.length) setRows(sorted)
        else setFailed(true)
      })
      .catch(() => {
        if (current) setFailed(true)
      })
    return () => {
      current = false
    }
  }, [wanted, attempt])

  if (rows) return <BulkEditModal type="system" items={rows} onClose={onClose} onSaved={onSaved} />

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t('bulkEdit.title', { count: wanted.length })}
      style={overlay}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div ref={dialogRef} style={panel}>
        {failed ? (
          <LoadError
            onRetry={() => {
              // The retry button goes away with the error; keep focus on a
              // control that stays, so Escape and Tab still work while it
              // loads again.
              closeRef.current?.focus()
              setAttempt((n) => n + 1)
            }}
          />
        ) : (
          <div role="status" style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <Spinner size={24} decorative />
            <span>{t('common.loading')}</span>
          </div>
        )}
        <button ref={closeRef} type="button" onClick={onClose} style={{ alignSelf: 'flex-end' }}>
          {t('common.close')}
        </button>
      </div>
    </div>
  )
}

const overlay: CSSProperties = {
  position: 'fixed',
  inset: 0,
  zIndex: 1200,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'var(--scrim)',
  padding: 16,
}
const panel: CSSProperties = {
  background: 'var(--bg-panel)',
  border: '1px solid var(--border)',
  borderRadius: 10,
  padding: 24,
  width: 360,
  maxWidth: '94vw',
  display: 'flex',
  flexDirection: 'column',
  gap: 16,
  boxSizing: 'border-box',
}
