import { LuPlus, LuTrash2, LuChevronUp, LuChevronDown } from 'react-icons/lu'
import { useTranslation } from 'react-i18next'
import DerivedCell from './DerivedCell'
import type { FieldDefinition } from './FieldRenderer'
import { ghostBtn, iconBtn, fieldLabel } from './characterStyles'
import { emptyCellFor } from './expressions'
import { BLANK_ROWS, usePrintMode } from './print/printMode'

/** One column of a list: a field definition with the key it is stored under. */
interface ListColumn extends FieldDefinition {
  key: string
  flex?: number
  default?: unknown
  default_from?: unknown
  // Shown but not typed into: a record the sheet writes itself.
  readonly?: boolean
}

interface ListFieldDefinition extends FieldDefinition {
  columns?: ListColumn[]
  empty_text?: string
  add_label?: string
}

type Row = Record<string, unknown>

export interface ListFieldProps {
  name: string
  definition?: ListFieldDefinition
  value?: unknown
  onChange?: (value: Row[]) => void
  readOnly?: boolean
  hideLabel?: boolean
  /** The rows as the sheet reads them, with `default_from` cells worked out. */
  derivedRows?: unknown
}

/**
 * A repeatable table of typed rows — equipment, attacks, spell slots.
 *
 * Each column is itself a field definition, rendered through `FieldRenderer`,
 * so a column gains every type the renderer supports without this file knowing
 * about any of them.
 *
 * Rows are addressed by index rather than by a generated id. A row is only ever
 * meaningful in its position here, and storing an id would put a key in the
 * character's data that the schema never declared — which the server would
 * strip on the way in anyway.
 *
 * A column with `default_from` shows its worked-out value in an empty cell,
 * marked as automatic. Typing over it makes the cell the player's, and
 * clearing it hands it back. The derived value is only ever shown: every edit
 * writes the stored rows, so changing a relative's name does not freeze their
 * age at what it read that day.
 */
export default function ListField({
  name,
  definition = {},
  value,
  onChange,
  readOnly: locked = false,
  hideLabel = false,
  derivedRows,
}: ListFieldProps) {
  const { t } = useTranslation()
  const print = usePrintMode()
  // Nothing to press on paper, but the cells keep their boxes.
  const readOnly = locked || print
  const columns = definition.columns || []
  const stored: Row[] = Array.isArray(value) ? value : []
  // An empty list is a few blank rows on paper, to fill in by hand.
  const blank = print && !stored.length && columns.length > 0
  const rows = blank ? Array.from({ length: BLANK_ROWS }, (): Row => ({})) : stored
  const derived: unknown[] = Array.isArray(derivedRows) ? derivedRows : []

  const setRow = (index: number, key: string, cellValue: unknown) => {
    const next = rows.map((row, i) => (i === index ? { ...row, [key]: cellValue } : row))
    onChange?.(next)
  }

  const addRow = () => {
    const blank: Row = {}
    for (const column of columns) {
      // A derived column's `default` is only its formula's fallback; stored,
      // it would be a value the formula never replaced.
      blank[column.key] =
        'default' in column && !column.default_from ? column.default : emptyCellFor(column.type)
    }
    onChange?.([...rows, blank])
  }

  const removeRow = (index: number) => onChange?.(rows.filter((_, i) => i !== index))

  const moveRow = (index: number, delta: number) => {
    const target = index + delta
    if (target < 0 || target >= rows.length) return
    const next = [...rows]
    ;[next[index], next[target]] = [next[target], next[index]]
    onChange?.(next)
  }

  return (
    <div className="gc-list">
      {definition.label && !hideLabel ? <div style={fieldLabel}>{definition.label}</div> : null}

      {rows.length === 0 ? (
        print ? null : (
          <p style={{ color: 'var(--text-muted)', fontSize: 13, margin: '4px 0 8px' }}>
            {definition.empty_text || t('characters.listEmpty')}
          </p>
        )
      ) : (
        <div style={{ display: 'grid', gap: 6 }}>
          {/* Column headings, shown once rather than repeated per row — a label
              above every cell of every row makes a table unreadable. */}
          <div
            style={{
              display: 'flex',
              gap: 8,
              alignItems: 'center',
              fontSize: 11,
              textTransform: 'uppercase',
              letterSpacing: '0.04em',
              color: 'var(--text-muted)',
            }}
          >
            {columns.map((column) => (
              <div key={column.key} style={{ flex: column.flex || 1, minWidth: 0 }}>
                {column.label || column.key}
              </div>
            ))}
            {readOnly ? null : <div style={{ width: 84, flexShrink: 0 }} />}
          </div>

          {rows.map((row, index) => (
            <div
              // Index is the row's identity here; see the note above.
              key={index}
              style={{ display: 'flex', gap: 8, alignItems: 'center' }}
            >
              {columns.map((column) => (
                <div key={column.key} style={{ flex: column.flex || 1, minWidth: 0 }}>
                  <DerivedCell
                    name={`${name}.${index}.${column.key}`}
                    definition={{ ...column, label: column.label || column.key }}
                    stored={row?.[column.key]}
                    worked={cellOf(derived[index], column.key)}
                    onChange={
                      readOnly || column.readonly === true
                        ? undefined
                        : (v) => setRow(index, column.key, v)
                    }
                    readOnly={locked || column.readonly === true}
                    hideLabel
                  />
                </div>
              ))}

              {readOnly ? null : (
                <div style={{ display: 'flex', gap: 2, width: 84, flexShrink: 0 }}>
                  <button
                    type="button"
                    onClick={() => moveRow(index, -1)}
                    disabled={index === 0}
                    aria-label={t('characters.moveRowUp')}
                    title={t('characters.moveRowUp')}
                    style={{ ...iconBtn, opacity: index === 0 ? 0.3 : 1 }}
                  >
                    <LuChevronUp size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => moveRow(index, 1)}
                    disabled={index === rows.length - 1}
                    aria-label={t('characters.moveRowDown')}
                    title={t('characters.moveRowDown')}
                    style={{ ...iconBtn, opacity: index === rows.length - 1 ? 0.3 : 1 }}
                  >
                    <LuChevronDown size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => removeRow(index)}
                    aria-label={t('characters.removeRow')}
                    title={t('characters.removeRow')}
                    style={iconBtn}
                  >
                    <LuTrash2 size={14} />
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {readOnly ? null : (
        <button
          type="button"
          onClick={addRow}
          style={{ ...ghostBtn, marginTop: 8, fontSize: 12, padding: '6px 12px' }}
        >
          <LuPlus size={13} />
          {definition.add_label || t('characters.addRow')}
        </button>
      )}
    </div>
  )
}

// One cell of a derived row, if there is one.
function cellOf(row: unknown, key: string): unknown {
  return row && typeof row === 'object' ? (row as Row)[key] : undefined
}
