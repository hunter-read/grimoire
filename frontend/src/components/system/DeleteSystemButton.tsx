import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuTrash2 } from 'react-icons/lu'
import api from '../../api'
import useAsyncAction from '../../hooks/useAsyncAction'
import ConfirmModal from '../settings/ConfirmModal'

interface DeleteSystemButtonProps {
  systemId: string
  name: string
  /** Called once the system is gone. */
  onDeleted: () => void
}

/**
 * Deletes an empty system (issue #1017): the row a moved or renamed folder
 * leaves behind with 0 books, kept by the scanner because it had been edited.
 * The editor only offers it for a system with no books and no systems inside;
 * the server still refuses one a campaign is played in, and says so here.
 */
export default function DeleteSystemButton({ systemId, name, onDeleted }: DeleteSystemButtonProps) {
  const { t } = useTranslation()
  const [confirming, setConfirming] = useState(false)
  const { run, busy, error } = useAsyncAction()

  const remove = () => {
    setConfirming(false)
    void run(async () => {
      await api.delete(`/systems/${systemId}`)
      onDeleted()
    })
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setConfirming(true)}
        disabled={busy}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 6,
          padding: '10px 18px',
          borderRadius: 6,
          background: 'none',
          border: '1px solid var(--danger)',
          color: 'var(--danger)',
          fontSize: 14,
          marginTop: 8,
          marginLeft: 'auto',
          cursor: 'pointer',
        }}
      >
        <LuTrash2 size={14} />
        {t('systemEditor.deleteSystem')}
      </button>
      {error && (
        <span role="alert" style={{ marginTop: 8, fontSize: 13, color: 'var(--danger)' }}>
          {error}
        </span>
      )}
      {confirming && (
        <ConfirmModal
          title={t('systemEditor.deleteTitle', { name })}
          message={t('systemEditor.deleteMessage')}
          confirmLabel={t('systemEditor.deleteSystem')}
          onConfirm={remove}
          onClose={() => setConfirming(false)}
        />
      )}
    </>
  )
}
