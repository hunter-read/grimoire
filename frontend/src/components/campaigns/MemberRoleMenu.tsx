import { useEffect, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { LuCrown, LuEllipsisVertical, LuShield, LuShieldOff } from 'react-icons/lu'
import useAnchoredMenu from '../../hooks/useAnchoredMenu'
import useMenuKeyboard from '../../hooks/useMenuKeyboard'
import { smallBtn } from './memberStyles'

const MENU_WIDTH = 230

export interface MemberRoleMenuProps {
  name: string
  isGm: boolean
  /** Whether the campaign could be theirs: they have joined, and their account may run one. */
  canOwn: boolean
  onSetRole: (role: 'gm' | 'player') => void
  onTransfer: () => void
}

/**
 * What the owner may make of a member: one of the campaign's GMs, a player
 * again, or its new owner. Handing it on is shown but disabled for somebody who
 * can't have it, with why, rather than left out for the owner to look for.
 */
export default function MemberRoleMenu({
  name,
  isGm,
  canOwn,
  onSetRole,
  onTransfer,
}: MemberRoleMenuProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const { triggerRef, panelRef, style } = useAnchoredMenu(open, { width: MENU_WIDTH })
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

  const run = (action: () => void) => () => {
    setOpen(false)
    action()
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={t('members.roleMenu', { name })}
        aria-haspopup="menu"
        aria-expanded={open}
        style={smallBtn('var(--text-muted)')}
      >
        <LuEllipsisVertical size={13} aria-hidden="true" />
      </button>
      {open &&
        createPortal(
          <div
            ref={panelRef}
            role="menu"
            aria-label={t('members.roleMenu', { name })}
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
            <button
              type="button"
              role="menuitem"
              onClick={run(() => onSetRole(isGm ? 'player' : 'gm'))}
              style={itemStyle}
            >
              {isGm ? (
                <LuShieldOff size={14} aria-hidden="true" />
              ) : (
                <LuShield size={14} aria-hidden="true" />
              )}
              {isGm ? t('members.makePlayer') : t('members.makeGm')}
            </button>
            <button
              type="button"
              role="menuitem"
              aria-disabled={!canOwn}
              onClick={canOwn ? run(onTransfer) : undefined}
              style={canOwn ? itemStyle : { ...itemStyle, cursor: 'default' }}
            >
              <LuCrown size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
              <span style={{ color: canOwn ? undefined : 'var(--text-muted)' }}>
                {t('members.makeOwner')}
                {!canOwn && (
                  <span style={{ display: 'block', fontSize: 11 }}>
                    {t('members.makeOwnerUnavailable')}
                  </span>
                )}
              </span>
            </button>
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
  color: 'var(--text)',
  textAlign: 'left',
}
