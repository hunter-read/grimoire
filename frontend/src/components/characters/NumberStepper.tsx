import type { CSSProperties, ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LuMinus, LuPlus, LuRotateCcw } from 'react-icons/lu'
import { iconBtn } from './characterStyles'
import { clampTo, numberOf } from './numberStep'

export interface NumberStepperProps {
  /** The number box the buttons sit around, still there to type into. */
  children: ReactNode
  value: unknown
  label: string
  min?: number
  max?: number
  onChange?: (value: number) => void
  /** Where the reset button puts the value; no reset button without one. */
  resetTo?: number
}

const step: CSSProperties = {
  ...iconBtn,
  padding: 4,
  border: '1px solid var(--border)',
  borderRadius: 6,
  flexShrink: 0,
}

/**
 * −/+ buttons around a number field - `<g-field stepper>` (issue #1081).
 *
 * A sheet used to spend two or three `actions` on every field it wanted to
 * step, and ran out after about ten. These buttons belong to the field instead:
 * one press is one, held to the field's `min` and `max`, and the box between
 * them still takes a typed number. An empty field steps from 0 (or its `min`).
 * `stepper="reset"` adds a button back to the field's `default`.
 */
export default function NumberStepper({
  children,
  value,
  label,
  min,
  max,
  onChange,
  resetTo,
}: NumberStepperProps) {
  const { t } = useTranslation()
  const current = numberOf(value)
  const from = current ?? clampTo(0, min, max)
  const atMin = current !== null && typeof min === 'number' && current <= min
  const atMax = current !== null && typeof max === 'number' && current >= max
  const by = (delta: number) => onChange?.(clampTo(from + delta, min, max))

  return (
    <div className="gc-stepper" style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
      <button
        type="button"
        className="gc-stepper-button"
        aria-label={t('characters.stepper.decrease', { label })}
        title={t('characters.stepper.decrease', { label })}
        disabled={!onChange || atMin}
        onClick={() => by(-1)}
        style={step}
      >
        <LuMinus size={12} aria-hidden="true" />
      </button>
      <div style={{ flex: 1, minWidth: 0 }}>{children}</div>
      <button
        type="button"
        className="gc-stepper-button"
        aria-label={t('characters.stepper.increase', { label })}
        title={t('characters.stepper.increase', { label })}
        disabled={!onChange || atMax}
        onClick={() => by(1)}
        style={step}
      >
        <LuPlus size={12} aria-hidden="true" />
      </button>
      {resetTo !== undefined && (
        <button
          type="button"
          className="gc-stepper-button gc-stepper-reset"
          aria-label={t('characters.stepper.reset', { label })}
          title={t('characters.stepper.reset', { label })}
          disabled={!onChange || current === resetTo}
          onClick={() => onChange?.(resetTo)}
          style={step}
        >
          <LuRotateCcw size={12} aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
