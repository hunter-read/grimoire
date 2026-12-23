import { useEffect, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { IconType } from 'react-icons'
import { LuEllipsisVertical } from 'react-icons/lu'
import useAnchoredMenu from '../../../hooks/useAnchoredMenu'
import useMenuKeyboard from '../../../hooks/useMenuKeyboard'
import { smallBtn } from '../memberStyles'

export interface SessionMenuItem {
  key: string
  label: string
  Icon: IconType
  danger?: boolean
  onClick: () => void
}

/** What the viewer may do with a session, behind one button. */
export default function SessionMenu({ label, items }: { label: string; items: SessionMenuItem[] }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const { triggerRef, panelRef, style } = useAnchoredMenu(open, { width: 210 })
  useMenuKeyboard(open, panelRef, triggerRef, () => setOpen(false))

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      const target = e.target as Node
      if (triggerRef.current?.contains(target) || panelRef.current?.contains(target)) return
      setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open, triggerRef, panelRef])

  if (!items.length) return null
  const name = t('gameSessions.menu', { title: label })
  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={name}
        aria-haspopup="menu"
        aria-expanded={open}
        style={smallBtn('var(--text-muted)')}
      >
        <LuEllipsisVertical size={15} aria-hidden="true" />
      </button>
      {open &&
        createPortal(
          <div
            ref={panelRef}
            role="menu"
            aria-label={name}
            style={{
              ...style,
              zIndex: 2000,
              padding: '4px 0',
              borderRadius: 8,
              background: 'var(--bg-panel)',
              border: '1px solid var(--border)',
              boxShadow: '0 6px 20px var(--shadow)',
            }}
          >
            {items.map(({ key, label: text, Icon, danger, onClick }) => (
              <button
                key={key}
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false)
                  onClick()
                }}
                style={{ ...itemStyle, color: danger ? 'var(--danger)' : 'var(--text)' }}
              >
                <Icon size={14} aria-hidden="true" /> {text}
              </button>
            ))}
          </div>,
          document.body
        )}
    </>
  )
}

const itemStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 10,
  width: '100%',
  padding: '9px 12px',
  background: 'none',
  border: 'none',
  cursor: 'pointer',
  fontSize: 13,
  textAlign: 'left',
}
