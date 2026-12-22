import { useTranslation } from 'react-i18next'
import { LuSend } from 'react-icons/lu'
import type { SendSubject } from '../../api/connectors'
import { useAuth } from '../../context/AuthContext'
import type { DetailMenuItem } from '../media/DetailMoreMenu'
import SendDialog from './SendDialog'
import useConnectors from './useConnectors'

/**
 * "Send to <service>" entries for a detail page's overflow menu: one per
 * installed connector that takes this kind of item. Empty for a guest, who
 * has no connections, and while nothing is installed.
 */
export default function useSendMenuItems(
  subject: SendSubject | null,
  title: string
): DetailMenuItem[] {
  const { t } = useTranslation()
  const user = useAuth()?.user
  const allowed = Boolean(subject) && Boolean(user) && user?.role !== 'guest'
  const { connectors } = useConnectors(allowed)
  if (!allowed || !subject || !connectors) return []
  return connectors
    .filter((c) => subject.kind in c.sends)
    .map((c) => ({
      key: `send-${c.id}`,
      label: t('connectors.send.menu', { service: c.name }),
      icon: <LuSend size={14} aria-hidden="true" />,
      render: (onClose: () => void) => (
        <SendDialog subject={subject} title={title} connectorId={c.id} onClose={onClose} />
      ),
    }))
}
