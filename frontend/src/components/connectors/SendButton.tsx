import { useState } from 'react'
import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuSend } from 'react-icons/lu'
import type { SendSubject } from '../../api/connectors'
import { useAuth } from '../../context/AuthContext'
import SendDialog from './SendDialog'
import useConnectors from './useConnectors'

export interface SendButtonProps {
  subject: SendSubject
  /** What is being sent, shown in the dialog. */
  title: string
  style?: CSSProperties
  size?: number
  /** A caution shown in the dialog, such as for a private page. */
  notice?: string
}

/**
 * An icon button that sends an item to another service, for a toolbar with no
 * overflow menu. Shows nothing until a connector add-on that takes this kind
 * of item is installed, and nothing to a guest.
 */
export default function SendButton({ subject, title, style, size = 16, notice }: SendButtonProps) {
  const { t } = useTranslation()
  const user = useAuth()?.user
  const allowed = Boolean(user) && user?.role !== 'guest'
  const { connectors } = useConnectors(allowed)
  const [open, setOpen] = useState(false)
  const usable = (connectors ?? []).filter((c) => subject.kind in c.sends)
  if (!allowed || usable.length === 0) return null
  const label =
    usable.length === 1
      ? t('connectors.send.menu', { service: usable[0].name })
      : t('connectors.send.menuAny')
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={label}
        title={label}
        style={style}
      >
        <LuSend size={size} />
      </button>
      {open && (
        <SendDialog
          subject={subject}
          title={title}
          connectorId={usable.length === 1 ? usable[0].id : undefined}
          notice={notice}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}
