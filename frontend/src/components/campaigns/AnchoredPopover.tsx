import { useEffect, useRef, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import useAnchoredMenu from '../../hooks/useAnchoredMenu'
import useDialogFocus from '../../hooks/useDialogFocus'

/**
 * A panel anchored below a trigger element, portalled to `document.body`.
 *
 * Follows CampaignActionsMenu's shape: `useAnchoredMenu` keeps it on screen and
 * recomputes on scroll/resize so an ancestor with `overflow` can't clip it, plus
 * click-outside and Escape to dismiss. Used for the invite and guest panels, which float over
 * the member roster rather than pushing it down inside the fixed-height card.
 *
 * `anchorRef` is the element to align under; `onClose` fires on outside click,
 * Escape, or a viewport change large enough that the anchor is gone.
 */
export interface AnchoredPopoverProps {
  anchorRef: RefObject<HTMLElement | null>
  onClose?: () => void
  width?: number
  /** The popover's name, announced when focus lands in it ("Invite, dialog"). */
  label?: string
  children?: ReactNode
}

export default function AnchoredPopover({
  anchorRef,
  onClose,
  width = 320,
  label,
  children,
}: AnchoredPopoverProps) {
  // The trigger is rendered by the caller, so the hook measures against the ref
  // it passes in rather than one of its own.
  const { panelRef, style } = useAnchoredMenu(true, { width, gap: 6, anchorRef })
  // Portaled to the end of <body>, so without this a keyboard user who opens it
  // can't reach it: focus moves in, Tab stays inside, Esc closes, and focus goes
  // back to the button that opened it.
  useDialogFocus(panelRef, { onClose })

  // The last press React saw inside the popover. A dialog the popover opens is
  // portalled elsewhere in the document, but its events still pass through here,
  // so a press in it is not taken for one outside.
  const pressInside = useRef<MouseEvent | null>(null)

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (e === pressInside.current) return
      const target = e.target as Node
      if (anchorRef?.current?.contains(target) || panelRef.current?.contains(target)) return
      onClose?.()
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose?.()
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [onClose, anchorRef, panelRef])

  return createPortal(
    <div
      ref={panelRef}
      role="dialog"
      aria-label={label}
      onMouseDownCapture={(e) => {
        pressInside.current = e.nativeEvent
      }}
      style={{
        ...style,
        zIndex: 2000,
        maxWidth: 'calc(100vw - 16px)',
        padding: '10px 14px 14px',
        borderRadius: 10,
        background: 'var(--bg-panel)',
        border: '1px solid var(--border)',
        boxShadow: '0 6px 20px var(--shadow)',
      }}
    >
      {children}
    </div>,
    document.body
  )
}
