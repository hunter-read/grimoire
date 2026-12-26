import { useId } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LuRotateCcw, LuLink } from 'react-icons/lu'
import { fieldInput, fieldLabel, iconBtn } from './characterStyles'
import OverridableValue from './OverridableValue'
import CompactNumber from './CompactNumber'
import NumberStepper from './NumberStepper'
import { clampTo, numberOf } from './numberStep'
import ListField from './ListField'
import MultiSelectField from './MultiSelectField'
import ContentRefField from './ContentRefField'
import ContentListField from './ContentListField'
import ImageField from './ImageField'
import TextMarkdown from '../TextMarkdown'
import { isMarkdownField } from './markdownField'
import PrintControl from './print/PrintControl'
import { usePrintMode } from './print/printMode'
import type { ContentTypeDefinition } from './ContentEntryDetail'

/** One option of a select or multiselect: a bare value, or a value with its label. */
export type Option = string | number | { value: string | number; label?: string }

/** A field definition from a schema - the keys this renderer reads. */
export interface FieldDefinition {
  type?: string
  label?: string
  min?: number
  max?: number
  rows?: number
  placeholder?: string
  options?: Option[]
  content_type?: string
  // A textarea's value is drawn as Markdown where it is read, not edited.
  format?: string
  // A definition carries more than this renderer reads - columns, on_pick,
  // per-entry fields - which the delegated renderers use.
  [key: string]: unknown
}

interface Props {
  name: string
  definition?: FieldDefinition
  value?: unknown
  // `meta` rides along from a content picker - the picked entry itself.
  onChange?: (value: unknown, meta?: unknown) => void
  readOnly?: boolean
  hideLabel?: boolean
  autoFocus?: boolean
  entries?: Record<string, unknown>
  schemaId?: string
  contentTypes?: Record<string, unknown>
  derived?: boolean
  onReset?: () => void
  onOverride?: (value: unknown) => void
  overridden?: boolean
  variant?: string
  derivedValue?: unknown
  /** `<g-field stepper>`: "" for −/+ around a number, "reset" for a reset too. */
  stepper?: string
  /** Read-only: draws the value's plain text, to make links of parts of it. */
  renderText?: (text: string) => ReactNode
}

/**
 * Renders one field from its schema definition and value.
 *
 * This is the single renderer the whole character system draws with. Phase 3
 * points it at content-catalog entries and Phase 4 at ruleset forms, so it
 * takes a field *definition* rather than anything sheet-specific, and it never
 * reaches for the character it belongs to.
 *
 * `readOnly` is a real mode, not a disabled input: a computed value and a
 * content-browser preview both render as text rather than as a greyed-out box
 * you can focus but not change.
 *
 * A field with `default_from` is still an ordinary editable field. `derived`
 * says the value shown was worked out from the player's choices; `onReset`,
 * once they have typed over it, hands it back to that automatic value. Neither
 * is set for a plain field, which renders exactly as it always did.
 *
 * On paper (`usePrintMode`) a control is drawn as its text in the same box, and
 * a value that is not there as a blank to write in.
 */
export default function FieldRenderer({
  name,
  definition = {},
  value,
  onChange,
  readOnly = false,
  hideLabel = false,
  autoFocus = false,
  // Catalog context, supplied by the sheet. Only the content fields use it, but
  // it rides on every field so a layout does not have to know which is which.
  entries = {},
  schemaId,
  contentTypes = {},
  derived = false,
  onReset,
  // For a read-only computed value: lets the player overrule it anyway.
  onOverride,
  overridden = false,
  // `compact` draws a number without its spinner, for tight boxes.
  variant,
  // The value as the sheet reads it. Only a list uses it: its rows with their
  // `default_from` cells worked out, shown in the cells the player left empty.
  derivedValue,
  stepper,
  renderText,
}: Props) {
  const { t } = useTranslation()
  const print = usePrintMode()
  const inputId = useId()
  const type = definition.type || 'text'
  const label = definition.label || name
  const contentType = String(definition.content_type || '')

  // These two render their own label and structure, so they are delegated to
  // whole rather than wrapped in the scalar field chrome below.
  if (type === 'list') {
    return (
      <ListField
        name={name}
        definition={definition}
        value={value}
        onChange={onChange}
        readOnly={readOnly}
        hideLabel={hideLabel}
        derivedRows={derivedValue}
      />
    )
  }
  if (type === 'multiselect') {
    return (
      <MultiSelectField
        name={name}
        definition={definition}
        value={value}
        onChange={onChange}
        readOnly={readOnly}
        hideLabel={hideLabel}
      />
    )
  }
  if (type === 'content_ref') {
    return (
      <ContentRefField
        name={name}
        definition={definition}
        value={value}
        entries={entries}
        schemaId={schemaId}
        typeDefinition={(contentTypes[contentType] || {}) as ContentTypeDefinition}
        onChange={onChange}
        readOnly={readOnly}
        hideLabel={hideLabel}
      />
    )
  }
  if (type === 'content_list') {
    return (
      <ContentListField
        name={name}
        definition={definition}
        value={value}
        entries={entries}
        schemaId={schemaId}
        typeDefinition={(contentTypes[contentType] || {}) as ContentTypeDefinition}
        onChange={onChange}
        readOnly={readOnly}
        hideLabel={hideLabel}
      />
    )
  }

  if (type === 'image') {
    // Uploads against the character rather than through `onChange`: its value
    // names a file only the server writes.
    return (
      <ImageField
        name={name}
        label={label}
        value={value}
        readOnly={readOnly}
        hideLabel={hideLabel}
      />
    )
  }

  const label_el = hideLabel ? null : (
    <label htmlFor={inputId} style={fieldLabel}>
      {label}
    </label>
  )

  if (readOnly) {
    return (
      <div className="gc-field gc-field-readonly">
        {label_el}
        <div
          id={inputId}
          style={{
            padding: '6px 8px',
            border: '1px solid transparent',
            // A page made for reading sets these; a sheet's boxes stay small.
            fontSize: 'var(--gc-read-size, 14px)',
            lineHeight: 'var(--gc-read-leading, inherit)',
            color: 'var(--text)',
            minHeight: 20,
          }}
        >
          {onOverride ? (
            <OverridableValue
              label={label}
              display={formatDisplay(type, value, definition, print)}
              raw={value}
              overridden={overridden}
              onOverride={onOverride}
            />
          ) : (
            formatDisplay(type, value, definition, print, renderText)
          )}
        </div>
      </div>
    )
  }

  if (print) {
    return (
      <div className="gc-field">
        {label_el}
        {renderPrinted(type, value, definition)}
      </div>
    )
  }

  const control = renderControl({
    inputId,
    type,
    definition,
    value,
    onChange,
    autoFocus,
    label,
    variant,
    stepper,
  })
  if (!derived && !onReset) {
    return (
      <div className="gc-field">
        {label_el}
        {control}
      </div>
    )
  }

  // Beside the control rather than in the label, so it survives a layout that
  // hides labels - the HTML sheets mostly do.
  // A small linked-chain icon rather than a word: on a sheet with a dozen
  // derived values, "AUTO" beside each one - every saving throw box - was more
  // prominent than the values themselves. The meaning is in the tooltip and
  // the accessible name.
  const marker = derived ? (
    <span
      role="img"
      title={t('characters.autoValueHint')}
      aria-label={t('characters.autoValueHint')}
      style={{ display: 'inline-flex', color: 'var(--text-muted)', opacity: 0.55, flexShrink: 0 }}
    >
      <LuLink size={11} />
    </span>
  ) : (
    <button
      type="button"
      onClick={onReset}
      aria-label={t('characters.resetToAuto')}
      title={t('characters.resetToAuto')}
      style={{ ...iconBtn, padding: 2 }}
    >
      <LuRotateCcw size={12} aria-hidden="true" />
    </button>
  )

  return (
    <div className="gc-field">
      {label_el}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <div style={{ flex: 1, minWidth: 0 }}>{control}</div>
        {marker}
      </div>
    </div>
  )
}

interface ControlArgs {
  inputId: string
  type: string
  definition: FieldDefinition
  value: unknown
  onChange?: (value: unknown) => void
  autoFocus: boolean
  label: string
  variant?: string
  stepper?: string
}

function renderControl({
  inputId,
  type,
  definition,
  value,
  onChange,
  autoFocus,
  label,
  variant,
  stepper,
}: ControlArgs): ReactNode {
  // A control shows what it was given; anything that is not text or a number
  // shows as empty rather than "[object Object]".
  const shown = typeof value === 'string' || typeof value === 'number' ? value : ''
  const commonStyle = fieldInput

  switch (type) {
    case 'number': {
      const box = renderNumberBox({ inputId, definition, value, onChange, autoFocus, variant })
      if (stepper === undefined) return box
      // A field worked out by `default_from` already offers its own way back,
      // to the automatic value, so its stepper adds no second reset. The
      // target is held to the bounds, as the server holds what it stores.
      const resetTo =
        stepper === 'reset' && !definition.default_from
          ? clampTo(numberOf(definition.default) ?? 0, definition.min, definition.max)
          : undefined
      return (
        <NumberStepper
          value={value}
          label={label}
          min={definition.min}
          max={definition.max}
          onChange={onChange}
          resetTo={resetTo}
        >
          {box}
        </NumberStepper>
      )
    }

    case 'checkbox':
      return (
        <input
          id={inputId}
          type="checkbox"
          checked={!!value}
          autoFocus={autoFocus}
          onChange={(e) => onChange?.(e.target.checked)}
          aria-label={label}
          style={{ width: 16, height: 16, accentColor: 'var(--gold)' }}
        />
      )

    case 'textarea':
      return (
        <textarea
          id={inputId}
          value={shown}
          rows={definition.rows || 4}
          placeholder={definition.placeholder || ''}
          autoFocus={autoFocus}
          onChange={(e) => onChange?.(e.target.value)}
          style={{ ...commonStyle, resize: 'vertical', fontFamily: 'inherit' }}
        />
      )

    case 'select':
      return (
        <select
          id={inputId}
          value={shown}
          autoFocus={autoFocus}
          onChange={(e) => onChange?.(e.target.value)}
          style={commonStyle}
        >
          <option value="">—</option>
          {(definition.options || []).map((option) => {
            const optionValue = optionValueOf(option)
            const optionLabel = typeof option === 'object' ? option.label || option.value : option
            return (
              <option key={optionValue} value={optionValue}>
                {optionLabel}
              </option>
            )
          })}
        </select>
      )

    default:
      return (
        <input
          id={inputId}
          type="text"
          value={shown}
          placeholder={definition.placeholder || ''}
          autoFocus={autoFocus}
          onChange={(e) => onChange?.(e.target.value)}
          style={commonStyle}
        />
      )
  }
}

interface NumberBoxArgs {
  inputId: string
  definition: FieldDefinition
  value: unknown
  onChange?: (value: unknown) => void
  autoFocus: boolean
  variant?: string
}

/** A number field's own box: compact (no spinner) or the browser's number input. */
function renderNumberBox({
  inputId,
  definition,
  value,
  onChange,
  autoFocus,
  variant,
}: NumberBoxArgs): ReactNode {
  if (variant === 'compact') {
    return (
      <CompactNumber
        id={inputId}
        value={value as number | string | null | undefined}
        min={definition.min}
        max={definition.max}
        autoFocus={autoFocus}
        onChange={onChange}
        style={fieldInput}
      />
    )
  }
  const shown = typeof value === 'string' || typeof value === 'number' ? value : ''
  return (
    <input
      id={inputId}
      type="number"
      value={shown}
      min={definition.min}
      max={definition.max}
      autoFocus={autoFocus}
      onChange={(e) => onChange?.(e.target.value === '' ? null : Number(e.target.value))}
      style={{ ...fieldInput, textAlign: 'center' }}
    />
  )
}

/** The control for a field as it goes on paper: its text, in the same box. */
function renderPrinted(type: string, value: unknown, definition: FieldDefinition): ReactNode {
  if (type === 'checkbox') {
    // Still a checkbox: a box to tick reads the same on paper.
    return <input type="checkbox" checked={!!value} readOnly style={{ width: 16, height: 16 }} />
  }
  const text = formatDisplay(type, value, definition, true)
  if (type === 'textarea') {
    // As tall as the sheet drew it, so there is room to write.
    const minHeight = `calc(${definition.rows || 4} * 1.2em + 14px)`
    return (
      <PrintControl control="textarea" style={{ ...fieldInput, minHeight }}>
        {text}
      </PrintControl>
    )
  }
  if (type === 'select') {
    return (
      <PrintControl control="select" style={fieldInput}>
        {text}
      </PrintControl>
    )
  }
  const isNumber = type === 'number'
  return (
    <PrintControl
      control="input"
      type={isNumber ? 'number' : 'text'}
      style={isNumber ? { ...fieldInput, textAlign: 'center' } : fieldInput}
    >
      {text}
    </PrintControl>
  )
}

// Read-only display. A checkbox reads as a tick rather than "true", and a select
// shows its option's label rather than the stored value — the value is an
// identifier, and showing it would leak a detail the player never chose.
function optionValueOf(option: Option) {
  return typeof option === 'object' ? option.value : option
}

function formatDisplay(
  type: string,
  value: unknown,
  definition: FieldDefinition,
  // On paper nothing there is a blank to write in, not a dash.
  print = false,
  renderText: (text: string) => ReactNode = (text) => text
) {
  const nothing = print ? '' : '—'
  if (type === 'checkbox') return value ? '✓' : nothing
  if (type === 'select') {
    const match = (definition.options || []).find((option) => optionValueOf(option) === value)
    if (match !== undefined) return typeof match === 'object' ? match.label || match.value : match
  }
  if (value === null || value === undefined || value === '') return nothing
  if (isMarkdownField(definition)) {
    return <TextMarkdown className="gc-markdown" text={String(value)} />
  }
  return renderText(String(value))
}
