import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuPrinter, LuRectangleHorizontal, LuRectangleVertical, LuX } from 'react-icons/lu'
import { ghostBtn, goldBtn, iconBtn } from '../characterStyles'
import { PAPER_SIZES, PRINT_SCALES } from './printOptions'
import type { Orientation, PaperSize, PrintOptions, PrintScale } from './printOptions'

interface Props {
  options: PrintOptions
  onChange: (patch: Partial<PrintOptions>) => void
  /** Whether the character has picks with a text worth adding. */
  hasEntries: boolean
  /** Waiting for the pictures before the print dialog opens. */
  busy: boolean
  onPrint: () => void
  onClose: () => void
}

const ORIENTATIONS: { value: Orientation; Icon: typeof LuPrinter }[] = [
  { value: 'portrait', Icon: LuRectangleVertical },
  { value: 'landscape', Icon: LuRectangleHorizontal },
]

/** The print view's controls, above the preview. None of it prints. */
export default function PrintOptionsBar({
  options,
  onChange,
  hasEntries,
  busy,
  onPrint,
  onClose,
}: Props) {
  const { t } = useTranslation()
  return (
    <div className="sheet-print-bar">
      <div style={row}>
        <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, flex: '1 1 auto' }}>
          {t('characters.printTitle')}
        </h2>
        <button
          type="button"
          onClick={onPrint}
          // Not `disabled`, which would drop the focus the dialog's keys rely on.
          aria-disabled={busy}
          style={{ ...goldBtn, opacity: busy ? 0.6 : 1 }}
        >
          <LuPrinter size={15} aria-hidden="true" />
          {t('characters.printNow')}
        </button>
        <button
          type="button"
          onClick={onClose}
          aria-label={t('common.close')}
          title={t('common.close')}
          style={iconBtn}
        >
          <LuX size={18} />
        </button>
      </div>
      <div style={row}>
        <div role="group" aria-label={t('characters.printOrientation')} style={{ display: 'flex' }}>
          {ORIENTATIONS.map(({ value, Icon }, index) => {
            const active = options.orientation === value
            return (
              <button
                key={value}
                type="button"
                aria-pressed={active}
                onClick={() => onChange({ orientation: value })}
                style={{
                  ...ghostBtn,
                  borderRadius: index ? '0 8px 8px 0' : '8px 0 0 8px',
                  marginLeft: index ? -1 : 0,
                  position: 'relative',
                  zIndex: active ? 1 : 0,
                  borderColor: active ? 'var(--gold)' : 'var(--border)',
                  color: active ? 'var(--gold)' : 'var(--text-dim)',
                }}
              >
                <Icon size={15} aria-hidden="true" />
                {t(`characters.printOrientations.${value}`)}
              </button>
            )
          })}
        </div>
        <label style={field}>
          {t('characters.printPaper')}
          <select
            value={options.paper}
            onChange={(event) => onChange({ paper: event.target.value as PaperSize })}
            style={select}
          >
            {Object.entries(PAPER_SIZES).map(([value, { label }]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label style={field}>
          {t('characters.printScale')}
          <select
            value={options.scale}
            onChange={(event) => onChange({ scale: event.target.value as PrintScale })}
            style={select}
          >
            {PRINT_SCALES.map((value) => (
              <option key={value} value={value}>
                {t(`characters.printScales.${value}`)}
              </option>
            ))}
          </select>
        </label>
        {hasEntries ? (
          <label style={{ ...field, cursor: 'pointer' }} title={t('characters.printEntriesHint')}>
            <input
              type="checkbox"
              checked={options.entries}
              onChange={(event) => onChange({ entries: event.target.checked })}
              style={{ width: 16, height: 16, accentColor: 'var(--gold)' }}
            />
            {t('characters.printEntries')}
          </label>
        ) : null}
      </div>
      <p style={{ margin: 0, fontSize: 13, color: 'var(--text-muted)' }}>
        {t('characters.printHint')}
      </p>
    </div>
  )
}

const row: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  flexWrap: 'wrap',
  gap: '8px 16px',
}

const field: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 8,
  fontSize: 13,
  color: 'var(--text-dim)',
}

const select: CSSProperties = { fontSize: 13, padding: '6px 8px' }
