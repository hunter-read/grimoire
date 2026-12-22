import { useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SMALL_BOOK, SPINNER_ART } from './SpinnerArt'
import { MIN_DETAILED_SIZE, type SpinnerVariant } from './spinnerVariants'
import './spinner.css'

export interface SpinnerProps {
  size?: number
  /** Which drawing to show. Under MIN_DETAILED_SIZE it is always the small book. */
  variant?: SpinnerVariant
  /**
   * Hide it from screen readers. Worked out on its own when the spinner sits
   * inside a button or link, which already says what is happening ("Saving…"),
   * so pass this only for some other labelled control.
   */
  decorative?: boolean
}

/**
 * A loading indicator. On its own it is a status, read as "Loading…". Inside a
 * control it is decoration: as a status there it became part of the control's
 * name, so a Save button read "Loading… Save".
 */
export default function Spinner({ size = 24, variant = 'book', decorative = false }: SpinnerProps) {
  const { t } = useTranslation()
  const ref = useRef<SVGSVGElement>(null)
  const [inControl, setInControl] = useState(false)
  useLayoutEffect(() => {
    setInControl(!!ref.current?.parentElement?.closest('button, a, [role="button"]'))
  }, [])
  const hidden = decorative || inControl
  return (
    <svg
      ref={ref}
      width={size}
      height={size}
      viewBox="0 0 48 48"
      className={inControl ? 'spinner spinner-in-control' : 'spinner'}
      {...(hidden
        ? { 'aria-hidden': true, focusable: 'false' }
        : { role: 'status', 'aria-label': t('common.loading') })}
    >
      {size < MIN_DETAILED_SIZE ? SMALL_BOOK : SPINNER_ART[variant]}
    </svg>
  )
}
