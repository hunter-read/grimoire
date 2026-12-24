import { createElement } from 'react'
import type { CSSProperties, ReactNode } from 'react'

interface Props {
  /** The control this stands in for. */
  control: 'input' | 'select' | 'textarea'
  /** An input's `type`, for a sheet that styles `input[type='number']`. */
  type?: string
  style?: CSSProperties
  children?: ReactNode
}

/**
 * A form control as it goes on paper: its text, in the control's own box.
 *
 * A real input cuts a long value off at its edge and a textarea hides what is
 * scrolled away, which on paper is lost. But a sheet's stylesheet sizes and
 * aligns those elements by name (`.stat input { font-size: 20px }`), so a plain
 * div would lose the sheet's look. This draws a `<gc-input>`, and
 * `printStylesheet` rewrites the sheet's `input` rules to match it too.
 */
export default function PrintControl({ control, type, style, children }: Props) {
  return createElement(`gc-${control}`, { type, style, 'data-print-control': control }, children)
}
